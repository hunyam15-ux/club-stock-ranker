"""AI 리서치 진행. 코드는 Claude 를 부르지 않는다: 할 일을 파일로 적어 주고, 사용자가 쓰는 Claude 가 적은 답을 검사해서 저장한다.

  python -m research.run start --codes 000660,MU --ask "가격이 꺾였나?"   종목 조사 시작(최대 4개. 이름으로 적어도 된다)
  python -m research.run start --ask "배당을 많이 주는 국내 종목"            주제를 정해 새 추천 시작. --ask 도 없으면 점수 순서로 조사해 기본형에 담을 추천
  python -m research.run next 작업폴더        적은 답을 검사하고 다음 할 일을 알려 준다. 할 일이 없을 때까지 되풀이한다
  python -m research.run save 작업폴더        다 끝난 조사를 site/data/research/ 에 저장한다(커밋하고 올리는 것은 따로)
  python -m research.run dry                지금 새로 뽑으면 조사할 종목만 보기

하는 순서는 .claude/skills/stock-research/SKILL.md. 지난 회차 파일은 고치지 않는다(추천 성적을 나중에 바꿀 수 없게).
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import sys
import time
from pathlib import Path

import yaml

from collector.strategy import PICK_PARTS
from collector.util import now_kst

from . import check, facts
from .desk import Desk, Skip, Stop, Wait

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("research")
MARKET = {"KR": "국내", "US": "미국"}
SCREEN_KEYS = ("mcap", "fper", "pbr", "roe", "margin", "sales_q", "op_q", "sales_next", "eps_next", "rev", "debt", "fcf", "div",
               "ret_3m", "ret_12m", "range", "vol")
SHORT_KEYS = ("mcap", "fper", "roe", "op_q", "rev", "div", "ret_3m", "ret_12m")


# ------------------------------------------------------------------ Claude 에게 보여 줄 글
def head(ctx: dict, ask: str) -> str:
    return (f"오늘은 {now_kst():%Y-%m-%d}입니다. 숫자 자료는 {ctx['data_at']} 기준입니다.\n"
            + (f"\n이번 요청: {ask}\n" if ask else "") + f"\n시장 상황\n{ctx['market'].lines()}\n")


def score(s: dict, full: bool = True) -> str:
    """사이트의 점수표에 있는 그대로: 순위, 점수, 기본점수의 항목별 점수, 깎은 점수. 지난 AI 점수는 적지 않는다(다시 조사할 때 끌려가지 않게)"""
    p = s["pick"]
    return f"{s['rank']}위 {p['score']:g}점" + (f" (기본점수 {p.get('base', p['score']):g}점: {' · '.join(f'{name} {p[k]}' for k, name in PICK_PARTS)}"
                                               + "".join(f" · {x['note']} −{x['pts']:g}점" for x in p.get("minus") or []) + ")" if full else "")


def candidate(s: dict, keys) -> str:
    return (f"{s['code']} {s['name']} ({MARKET[s['market']]}, {s['sector']}) — {score(s, keys is SCREEN_KEYS)}\n  "
            + " | ".join(f"{s['facts'][k]['label']} {s['facts'][k]['text']}" for k in keys if k in s["facts"]))


def sheet(s: dict) -> str:
    return (f"{s['name']} ({s['code']}{', ' + s['eng'] if s.get('eng') else ''}) — {MARKET[s['market']]} {s['exchange']}, {s['sector']}\n"
            f"회사 소개: {s['about']}\n사이트 점수: {score(s)}. 숫자로만 매긴 점수라 근거로 쓰지 않습니다.\n\n자료 줄\n{s['facts'].lines()}\n"
            + ("\n규칙으로 찾은 주의점: " + " / ".join(s["warnings"]) + "\n" if s["warnings"] else ""))


def packet(done: dict[str, dict]) -> str:
    """검토자와 의장이 읽는 묶음: 자료 + 검사를 마친 조사서. check 가 nofind 면 원문에서 숫자를 찾지 못한 주장이다."""
    return "\n\n".join(f"=== {c} ===\n{sheet(d['stock'])}\n조사서\n{json.dumps(d['dossier'], ensure_ascii=False)}" for c, d in done.items())


# ------------------------------------------------------------------ 답에서 형식 말고 더 볼 것
def once(rows: list[dict], need, whole: bool = True) -> list[str]:
    """need 의 종목이 rows 에 한 번씩 있는가. whole 이 False 면 일부만 있어도 된다"""
    codes = [r["code"] for r in rows]
    return ([f"빠진 종목: {c}" for c in need if whole and c not in codes] + [f"여기에 올 수 없는 종목: {c}" for c in dict.fromkeys(codes) if c not in need]
            + [f"두 번 적은 종목: {c}" for c in dict.fromkeys(codes) if codes.count(c) > 1])


def few(rows: list[dict], most: int) -> list[str]:
    return [f"최대 {most}개인데 {len(rows)}개를 골랐습니다"] if len(rows) > most else []


def kept(previous: list[dict], picks: list[dict]) -> list[str]:
    """keep·drop 이 이번 추천과 맞는가. 기본형은 이번 추천만 담으므로, 어긋나면 '유지'라고 적힌 종목이 말없이 빠진다"""
    now = {p["code"] for p in picks}
    return [f"{x['code']}: 이번 picks 에 {'있으니 keep' if x['code'] in now else '없으니 drop'} 이어야 합니다" for x in previous if (x["verdict"] == "keep") != (x["code"] in now)]


# ------------------------------------------------------------------ 단계
def universe(src, cfg) -> tuple[dict, dict]:
    """추천할 수 있는 종목 전체. Claude 가 자기를 만든 회사를 추천하는 일이 없게 그 회사는 뺀다."""
    stocks, ctx = facts.load(src)
    return {c: s for c, s in stocks.items() if c not in cfg["conflict"]["maker"]}, ctx


def in_order(stocks: dict, one_per_group: bool = True) -> list[dict]:
    """점수가 높은 순서. 기본형은 같은 그룹에서 한 종목만 담으므로 조사도 점수가 가장 높은 하나만 한다"""
    out, seen = [], set()
    for s in sorted(stocks.values(), key=lambda s: s["rank"]):
        if not one_per_group or not s["group"] or s["group"] not in seen:
            out.append(s)
            seen.add(s["group"])
    return out


def investigate(desk, src, cfg, ctx, todo: list[tuple[dict, list[str]]], ask: str) -> tuple[dict, list[dict]]:
    """종목마다 할 일을 적어 주고, 돌아온 조사서의 근거를 검사한다 → (조사를 마친 종목, 건너뛴 종목)"""
    got, done, skipped, wait, pages = {}, {}, [], [], check.Pages(desk.dir / "pages.json")
    for s, questions in todo:
        try:
            facts.add_detail(src, s)
        except Exception as e:  # noqa: BLE001  상세 파일이 없어도 기본 자료로 조사한다
            log.warning("%s 상세 자료 없음: %s", s["code"], e)
        prompt = (head(ctx, ask) + f"\n맡은 종목\n{sheet(s)}\n웹 검색은 최대 {cfg['limits']['searches']}번입니다.\n\n꼭 답할 질문\n"
                  + "\n".join(f"- {q}" for q in questions))
        try:
            got[s["code"]] = (s, *desk.ask("dossier", prompt, s["code"]))
        except Skip as e:
            skipped.append({"code": s["code"], "why": str(e)})
        except Wait as w:
            wait += w.todo
    pages.load(url for _, _, found in got.values() for url in found)
    for code, (s, raw, found) in got.items():
        ck = check.Checker(s["facts"], found, pages)
        done[code] = {"stock": s, "checker": ck, "dossier": ck.dossier(raw)}
        if ck.notes or not (desk.dir / "review.json").exists():      # 검토까지 넘어갔으면 아직 남은 문제만 다시 보여 준다
            desk.said += [f"{code} {s['name']} — {ck.summary()}", *(f"  - {n}" for n in ck.notes)]
    if wait:
        raise Wait(*wait)
    return done, skipped


def review(desk, ctx, done, ask) -> tuple[dict, str]:
    d, _ = desk.ask("review", head(ctx, ask) + "\n" + packet(done), also=lambda a: once(a["reviews"], done), after=[f"dossier-{c}" for c in done])
    d2, _ = desk.ask("grade", head(ctx, ask) + "\n" + packet(done), also=lambda a: once(a["grades"], done), after=[f"dossier-{c}" for c in done])
    two = {x["code"]: x["grades"] for x in d2["grades"]}
    return {r["code"]: {**r, "grades": {k: average(g, two[r["code"]][k]) for k, g in r["grades"].items()}} for r in d["reviews"]}, d["overlap"]


def average(a: dict, b: dict) -> dict:
    """두 사람이 매긴 점수의 평균. 서로 다르면 두 이유를 다 적는다"""
    n = (a["n"] + b["n"]) / 2
    return {"n": int(n) if n == int(n) else n, "each": [a["n"], b["n"]], "why": a["why"] if a["n"] == b["n"] else f"{a['why']} (다른 채점자는 {b['n']}점: {b['why']})"}


def last_picks(out: Path, stocks: dict) -> tuple[list[dict], str]:
    """가장 최근 추천과, 의장에게 보여 줄 글"""
    ed = next((e for e in read_index(out)["editions"] if e["kind"] == "picks" and not e.get("ask")), None)
    if not ed:
        return [], "지난 추천: 없음(첫 회차)"
    old = json.loads((out / f"{ed['id']}.json").read_text(encoding="utf-8"))
    rows = []
    for p in ed["picks"]:
        s = stocks.get(p["code"])
        now = f"지금 {s['facts']['price']['text']}, {score(s, False)}" if s else "지금 자료 없음"
        br = " / ".join(old["stocks"][p["code"]]["dossier"]["breakers"])
        rows.append(f"- {p['code']} {p['name']}: {ed['at'][:10]} 추천, 그때 {p['price_text']}, {now}. 이유: {p['one_line']} 생각을 바꿀 조건: {br}")
    return ed["picks"], "지난 추천\n" + "\n".join(rows)


def up_next(stocks: dict, old: list[dict], n: int) -> tuple[list[dict], list[dict]]:
    """(아직 조사하지 않은 종목을 점수 순서로 위에서부터 n종목, 그 안에 없는 지난 추천). 조사한 지 오래돼 AI 점수가 지워진 종목은 조사하지 않은 것과 같다.
    지난 추천은 다시 고르지 않으면 기본형에서 빠지므로 점수가 내려갔어도 다시 조사한다"""
    top = in_order({c: s for c, s in stocks.items() if not s["pick"].get("ai")})[:n]
    return top, [stocks[p["code"]] for p in old if p["code"] in stocks and all(s["code"] != p["code"] for s in top)]


def picks(desk, src, cfg, out: Path, ask: str) -> dict:
    stocks, ctx = universe(src, cfg)
    lim = cfg["limits"]
    n = {k.lower(): sum(s["market"] == k for s in stocks.values()) for k in MARKET}
    if ask:   # 주제가 있으면 점수 순서로 적은 목록에서 Claude 가 주제에 맞는 종목을 위에서부터 고른다. 기본형에 쓰지 않는 추천이라 지난 추천은 따지지 않는다
        old, old_text = [], "지난 추천: 없음(주제를 정한 추천은 따로 봅니다)"
        rows = in_order(stocks, one_per_group=False)[:lim["theme_list"]]
        by = {s["code"]: s for s in rows}
        d, _ = desk.ask("screen", head(ctx, ask) + f"\n깊게 조사할 종목을 {lim['deep_dive']}개까지 고르세요.\n\n점수 순서로 {len(rows)}종목\n" + "\n".join(candidate(s, SHORT_KEYS) for s in rows),
                        also=lambda a: few(a["selected"], lim["deep_dive"]) + once(a["selected"] + a["passed"], by, whole=False))
        chosen, n["listed"] = sorted(d["selected"], key=lambda x: by[x["code"]]["rank"]), len(rows)
    else:     # 조사할 종목은 점수가 정한다. Claude 는 무엇을 확인할지만 정한다
        old, old_text = last_picks(out, stocks)
        top, again = up_next(stocks, old, lim["deep_dive"])
        by = {s["code"]: s for s in top + again}
        d, _ = desk.ask("questions", head(ctx, ask) + f"\n{old_text}\n\n조사할 {len(by)}종목: 아직 조사하지 않은 종목 가운데 점수 순서로 위에서부터 {len(top)}종목"
                        + (f"과 지난 추천 {len(again)}종목" if again else "") + "\n" + "\n".join(candidate(s, SCREEN_KEYS) for s in by.values()), also=lambda a: once(a["stocks"], by))
        chosen, n["top"], n["again"] = sorted(d["stocks"], key=lambda x: list(by).index(x["code"])), len(top), len(again)
        n["fresh"] = True      # 화면에 "아직 조사하지 않은 종목 가운데" 라고 적는다
    why = {x["code"]: x["why"] for x in chosen}
    done, skipped = investigate(desk, src, cfg, ctx, [(by[x["code"]], x["questions"]) for x in chosen], ask)
    if len(done) < min(lim["min_dossiers"], len(chosen)) or not done:
        raise Stop(f"조사를 마친 종목이 {len(done)}개뿐이라 발표하지 않습니다")

    reviews, overlap = review(desk, ctx, done, ask)
    d2, _ = desk.ask("decide", head(ctx, ask) + f"\n{old_text}\n\n추천은 최대 {lim['final_picks']}개입니다.\n\n" + packet(done)
                     + "\n\n독립 검토\n" + json.dumps({"reviews": list(reviews.values()), "overlap": overlap}, ensure_ascii=False),
                     also=lambda a: few(a["picks"], lim["final_picks"]) + once(a["picks"] + a["dropped"], done) + once(a["previous"], [p["code"] for p in old]) + kept(a["previous"], a["picks"]),
                     after=["review", *(f"dossier-{c}" for c in done)])
    final = []
    for p in d2["picks"]:
        s, ck = done[p["code"]]["stock"], done[p["code"]]["checker"]
        ck.notes.clear()
        keys, web = ck.refs(p["refs"])
        final.append({**{k: v for k, v in p.items() if k != "refs"}, **card(s), "data": keys, "web": web,
                      "unchecked": ck.loose(" ".join((p["one_line"], p["why"], p["worry"], p["entry"])), done[p["code"]]["dossier"])})
        if final[-1]["unchecked"]:
            ck.notes.append(f"추천 글에만 있고 근거가 없는 숫자 — {', '.join(final[-1]['unchecked'])}")
        desk.said += [f"추천 {s['name']}: {n}" for n in ck.notes]
    gone = {x["code"]: x["why"] for x in d2["dropped"] + skipped}
    return {
        "kind": "picks", "headline": d2["headline"], "market_read": d2["market_read"], "overlap": overlap, "picks": final,
        "dropped": [{**card(by[c]), "why": gone[c]} for c in why if c in gone],
        "passed": [{**card(by[x["code"]]), "why": x["why"]} for x in d.get("passed") or []],
        "previous": [{"name": p["name"], "market": p["market"], **(card(stocks[p["code"]]) if p["code"] in stocks else {}), **x}   # 가격은 뺀 날까지의 성적에 쓴다
                     for p in old for x in d2["previous"] if x["code"] == p["code"]], "gaps": d2["gaps"],
        "funnel": {**n, "deep": len(done), "picks": len(final)},
        **book(cfg, ctx, done, reviews, why),
    }


def find(stocks: dict, text: str) -> str:
    """종목코드나 이름 → 종목코드. 하나로 정해지지 않으면 비슷한 종목을 알려 주고 멈춘다."""
    q = "".join(text.split()).lower()
    names = {c: ["".join(str(x).split()).lower() for x in (c, s["name"], s.get("eng")) if x] for c, s in stocks.items()}
    hit = [c for c, v in names.items() if q in v]
    if len(hit) == 1:
        return hit[0]
    near = hit or [c for c, v in names.items() if any(q in x for x in v)][:8]
    raise Stop(f"'{text}' 종목을 정할 수 없습니다. " + (f"코드로 적어 주세요: {', '.join(stocks[c]['name'] + ' ' + c for c in near)}" if near else
                                          "자료에 없습니다. 국내는 시총 1,000억 원, 미국은 100억 달러 이상만 자료가 있습니다"))


def study(desk, src, cfg, want: list[str], ask: str) -> dict:
    stocks, ctx = facts.load(src)
    codes = list(dict.fromkeys(find(stocks, w) for w in want))
    if set(codes) & set(cfg["conflict"]["maker"]):
        raise Stop("앤트로픽은 이 조사를 하는 Claude 를 만든 회사라서 조사하지 않습니다")
    questions = [ask] if ask else ["지금 사도 되는 가격인가?", "앞으로 6개월 안에 주가를 크게 움직일 일은 무엇인가?"]
    done, skipped = investigate(desk, src, cfg, ctx, [(stocks[c], questions) for c in codes], ask)
    if not done:
        raise Stop("조사를 마친 종목이 없습니다")
    reviews, overlap = review(desk, ctx, done, ask)
    return {"kind": "stock", "headline": next(iter(done.values()))["dossier"]["conclusion"], "overlap": overlap, "picks": [],
            "dropped": [{**card(stocks[x["code"]]), "why": x["why"]} for x in skipped], **book(cfg, ctx, done, reviews, {})}


# ------------------------------------------------------------------ 저장
def card(s: dict) -> dict:
    return {k: s[k] for k in ("code", "name", "market", "sector", "price", "shares", "rank")} | {"score": s["pick"]["score"], "price_text": s["facts"]["price"]["text"]}


def book(cfg, ctx, done, reviews, why) -> dict:
    total = {k: sum(d["checker"].count[k] for d in done.values()) for k in ("data", "page", "link", "nofind")}
    gone = [{"code": c, **x} for c, d in done.items() for x in d["checker"].dropped]
    return {"data_at": ctx["data_at"], "bench": ctx["bench"], "market": ctx["market"],
            "stocks": {c: {**card(d["stock"]), "exchange": d["stock"]["exchange"], "why_study": why.get(c, ""), "conflict": c in cfg["conflict"]["holders"],   # 화면이 이해관계 안내를 붙인다
                           "facts": d["stock"]["facts"], "dossier": d["dossier"], "review": reviews.get(c)}
                       for c, d in done.items()},
            "checks": {**total, "dropped": gone}}


def read_index(out: Path) -> dict:
    p = out / "index.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"editions": []}


def save(out: Path, ed: dict, desk: Desk, ask: str) -> str:
    out.mkdir(parents=True, exist_ok=True)
    now, by = now_kst(), desk.used.values()
    base = f"{now:%Y-%m-%d}" + ("-" + "-".join(ed["stocks"]) if ed["kind"] == "stock" else "")
    eid, i = base, 2
    while (out / f"{eid}.json").exists():
        eid, i = f"{base}-{i}", i + 1
    ed = {"id": eid, "at": f"{now:%Y-%m-%d %H:%M} KST", "ask": ask,
          "made_by": {"models": sorted({d["model"] for d in by}), "searches": sum(d.get("searches", 0) for d in by),
                      "separate_review": desk.used["review"]["separate"]}, **ed}
    (out / f"{eid}.json").write_text(json.dumps(ed, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    idx = read_index(out)
    idx["editions"].insert(0, {
        **{k: ed[k] for k in ("id", "kind", "at", "ask", "headline", "bench")},
        "picks": [{k: p[k] for k in ("code", "name", "market", "sector", "price", "price_text", "shares", "conviction", "action", "one_line")} for p in ed["picks"]],
        "previous": [{k: x.get(k) for k in ("code", "verdict", "price", "shares")} for x in ed.get("previous") or []],   # 성적표는 뺀 종목을 그날 가격까지만 계산한다
        "studied": [{"code": c, "name": s["name"], "market": s["market"]} for c, s in ed["stocks"].items()]})
    (out / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return eid


# ------------------------------------------------------------------ 실행
def begin(work: Path, codes: str, ask: str) -> Path:
    """새 작업 폴더. 무엇을 조사하는지는 request.json 에 적어 next·save 가 이어받는다."""
    want = [c.strip() for c in codes.split(",") if c.strip()]
    if len(want) > 4:          # 메모리 반도체처럼 같은 제품을 파는 네 곳을 한 번에 견줄 수 있게
        raise Stop("한 번에 4종목까지 조사합니다")
    base, i = f"{now_kst():%Y-%m-%d}-" + (re.sub(r"[^0-9A-Za-z가-힣.]+", "-", "-".join(want)) or "picks"), 2
    folder = work / base
    while folder.exists():
        folder, i = work / f"{base}-{i}", i + 1
    folder.mkdir(parents=True)
    (folder / "request.json").write_text(json.dumps({"codes": want, "ask": " ".join(ask.split())[:500]}, ensure_ascii=False), encoding="utf-8")
    return folder


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AI 리서치: 할 일을 적어 주고, Claude 가 적은 답을 검사해서 저장한다")
    ap.add_argument("step", choices=["start", "next", "save", "dry"])
    ap.add_argument("folder", nargs="?", help="next·save: start 가 알려 준 작업 폴더")
    ap.add_argument("--codes", default="", help="start: 이 종목만 조사(쉼표로 구분, 최대 4개). 비우면 새 추천")
    ap.add_argument("--ask", default="", help="start: 궁금한 점이나 주제")
    ap.add_argument("--src", default="", help="숫자 자료 위치(주소나 폴더). 비우면 config/research.yaml 의 source")
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "research"))
    ap.add_argument("--work", default=str(ROOT / "work"), help="작업 폴더를 만들 곳")
    args = ap.parse_args(argv)
    cfg = yaml.safe_load((ROOT / "config" / "research.yaml").read_text(encoding="utf-8"))
    where, out = args.src or cfg["source"], Path(args.out)
    if args.step == "dry":
        stocks = universe(facts.Source(where), cfg)[0]
        for name, rows in zip(("점수 순서", "지난 추천"), up_next(stocks, last_picks(out, stocks)[0], cfg["limits"]["deep_dive"])):
            print(f"{name} {len(rows)}종목", *[candidate(s, SCREEN_KEYS) for s in rows], sep="\n")
        return 0
    folder = None
    try:
        folder = begin(Path(args.work), args.codes, args.ask) if args.step == "start" else Path(args.folder or "")
        if not (folder / "request.json").exists():
            raise Stop(f"작업 폴더가 아닙니다: {folder}")
        folder = folder.resolve()
        req = json.loads((folder / "request.json").read_text(encoding="utf-8"))
        desk, src = Desk(folder), facts.Source(where, folder / "data")
        print(f"작업 폴더: {folder}")
        try:
            ed = study(desk, src, cfg, req["codes"], req["ask"]) if req["codes"] else picks(desk, src, cfg, out, req["ask"])
        finally:
            if args.step != "save":
                print(*desk.said, sep="\n", end="\n" if desk.said else "")
        if args.step != "save":
            print(f"\n조사가 모두 끝났습니다: {ed['headline']}", *(f"- {p['name']} ({p['action']}): {p['one_line']}" for p in ed["picks"]),
                  f'저장: python -m research.run save "{folder}"', sep="\n")
            return 0
        if req.get("saved"):
            raise Stop(f"이미 저장한 조사입니다: {req['saved']}")
        if time.time() - (folder / "data" / "latest.json").stat().st_mtime > 86400:   # 추천가는 발표한 날의 가격이어야 성적을 제대로 잰다
            raise Stop("숫자 자료를 받은 지 하루가 지났습니다. 작업 폴더의 data 폴더를 지우고 next 를 다시 돌려, 새 숫자와 어긋난 곳을 고친 뒤 저장하세요")
        eid = save(out, ed, desk, req["ask"])
        (folder / "request.json").write_text(json.dumps({**req, "saved": eid}, ensure_ascii=False), encoding="utf-8")
        print(f"저장했습니다: {out / (eid + '.json')} 과 index.json", f"올리고 나면 보이는 주소: {cfg['source'].removesuffix('/data')}/#/ai/{eid}", sep="\n")
    except Wait as w:
        print(f"\n남은 일 {len(w.todo)}가지")
        for name, bad in w.todo:
            print(*([f"- {name}.json 고치기", *(f"    {b}" for b in bad)] if bad else [f"- {name}.md 를 읽고 그대로 한 뒤 답을 {name}.json 에 적기"]), sep="\n")
        print(f'다 적은 다음: python -m research.run next "{folder}"')
        return int(args.step == "save")
    except Stop as e:
        print(f"멈췄습니다: {e}")
        if args.step == "start" and folder:
            shutil.rmtree(folder)   # 시작하지 못했으므로 방금 만든 폴더를 치운다
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")   # 윈도우에서 결과를 다른 프로그램이 받을 때 한글이 깨지지 않게
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    sys.exit(main())
