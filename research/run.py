"""AI 리서치 실행.

  python -m research.run                                      새 추천 만들기
  python -m research.run --ask "배당을 많이 주는 국내 종목 위주로"     주제를 정해 새 추천 만들기
  python -m research.run --codes 000660,MU --ask "가격이 꺾였나?"  종목만 조사하기(최대 3개)
  python -m research.run --title "[조사] 000660 MU"            GitHub 요청 글의 제목대로 실행(.github/workflows/research.yml)
  python -m research.run --dry                                Claude 를 부르지 않고 숫자 선별 결과만 보기(무료)

결과: site/data/research/{회차}.json 과 목록 index.json. 지난 회차 파일은 고치지 않는다(추천 성적을 나중에 바꿀 수 없게).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

import anthropic
import yaml

from collector.util import now_kst

from . import check, facts, prompts, shortlist
from .claude import Claude, Replay, Stop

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


def candidate(s: dict, keys) -> str:
    lens = " · ".join(shortlist.LENSES[k][0] for k in s.get("lenses") or [])
    return (f"{s['code']} {s['name']} ({MARKET[s['market']]}, {s['sector']})" + (f" — {lens}" if lens else "") + "\n  "
            + " | ".join(f"{s['facts'][k]['label']} {s['facts'][k]['text']}" for k in keys if k in s["facts"]))


def sheet(s: dict) -> str:
    return (f"{s['name']} ({s['code']}{', ' + s['eng'] if s.get('eng') else ''}) — {MARKET[s['market']]} {s['exchange']}, {s['sector']}\n"
            f"회사 소개: {s['about']}\n\n자료 줄\n{s['facts'].lines()}\n"
            + ("\n규칙으로 찾은 주의점: " + " / ".join(s["warnings"]) + "\n" if s["warnings"] else ""))


def packet(done: dict[str, dict]) -> str:
    """검토자와 의장이 읽는 묶음: 자료 + 검사를 마친 조사서. check 가 nofind 면 원문에서 숫자를 찾지 못한 주장이다."""
    return "\n\n".join(f"=== {c} ===\n{sheet(d['stock'])}\n조사서\n{json.dumps(d['dossier'], ensure_ascii=False)}" for c, d in done.items())


# ------------------------------------------------------------------ 단계
def universe(src, cfg) -> tuple[dict, dict]:
    """조사할 수 있는 종목 전체. Claude 가 자기를 만든 회사를 추천하는 일이 없게 그 회사는 뺀다."""
    stocks, ctx = facts.load(src)
    return {c: s for c, s in stocks.items() if c not in cfg["conflict"]["maker"]}, ctx


def twice(api, *a, **kw):
    """마지막 단계에서 실패하면 앞의 조사가 모두 헛일이 되므로 한 번 더 해 본다."""
    try:
        return api.ask(*a, **kw)
    except Stop as e:
        log.warning("%s — 한 번 더", e)
        return api.ask(*a, **kw)


def investigate(api, src, cfg, ctx, todo: list[tuple[dict, list[str]]], ask: str) -> tuple[dict, list[dict]]:
    """종목마다 조사하고 근거를 검사한다 → (조사를 마친 종목, 못 마친 종목). 비용 한도에 가까워지면 멈춘다."""
    lim, pages, done, failed, start = cfg["limits"], check.Pages(), {}, [], api.spent
    for s, questions in todo:
        each = (api.spent - start) / len(done) if done else 0   # 지금까지 종목 하나에 든 평균 비용
        if api.spent + max(each, 0.5) > lim["max_cost_usd"] - lim["reserve_usd"]:
            failed.append({"code": s["code"], "why": "비용 한도에 가까워져 조사하지 못했습니다."})
            continue
        try:
            facts.add_detail(src, s)
        except Exception as e:  # noqa: BLE001  상세 파일이 없어도 기본 자료로 조사한다
            log.warning("%s 상세 자료 없음: %s", s["code"], e)
        prompt = (head(ctx, ask) + f"\n맡은 종목\n{sheet(s)}\n검색은 최대 {lim['searches']}번입니다.\n\n꼭 답할 질문\n"
                  + "\n".join(f"- {q}" for q in questions))
        try:
            raw, found = api.ask("dossier", prompts.DOSSIER, prompt, prompts.DOSSIER_OUT, lim["searches"], s["code"])
        except (Stop, anthropic.APIError) as e:
            if not done and not isinstance(e, Stop):   # 첫 종목부터 안 되면 키나 잔액 문제일 수 있으니 바로 멈춘다. 그 뒤로는 이 종목만 건너뛴다
                raise
            log.warning("%s 조사 실패: %s", s["code"], e)
            failed.append({"code": s["code"], "why": "조사를 마치지 못했습니다."})
            continue
        ck = check.Checker(s["facts"], found, pages)
        done[s["code"]] = {"stock": s, "checker": ck, "questions": questions, "dossier": ck.dossier(raw)}
    return done, failed


def review(api, ctx, done, ask) -> tuple[dict, str]:
    d, _ = twice(api, "review", prompts.REVIEW, head(ctx, ask) + "\n" + packet(done), prompts.REVIEW_OUT)
    return {r["code"]: r for r in d["reviews"] if r["code"] in done}, d["overlap"]


def last_picks(out: Path, stocks: dict) -> tuple[list[dict], str]:
    """가장 최근 추천과, 의장에게 보여 줄 글"""
    ed = next((e for e in read_index(out)["editions"] if e["kind"] == "picks" and not e.get("ask")), None)
    if not ed:
        return [], "지난 추천: 없음(첫 회차)"
    old = json.loads((out / f"{ed['id']}.json").read_text(encoding="utf-8"))
    rows = []
    for p in ed["picks"]:
        s = stocks.get(p["code"])
        now = f"지금 {s['facts']['price']['text']}" if s else "지금 자료 없음"
        br = " / ".join(old["stocks"][p["code"]]["dossier"]["breakers"])
        rows.append(f"- {p['code']} {p['name']}: {ed['at'][:10]} 추천, 그때 {p['price_text']}, {now}. 이유: {p['one_line']} 생각을 바꿀 조건: {br}")
    return ed["picks"], "지난 추천\n" + "\n".join(rows)


def picks(api, src, cfg, out: Path, ask: str) -> dict:
    stocks, ctx = universe(src, cfg)
    lim = cfg["limits"]
    rows, n = shortlist.build(stocks, cfg["shortlist"])
    if ask:   # 주제가 있으면 숫자로 미리 거르지 않고 대상 전체를 짧게 보여 준다
        rows = [s for s in stocks.values() if shortlist.eligible(s, cfg["shortlist"])]
        n["shortlist"] = len(rows)
    by = {s["code"]: s for s in rows}
    old, old_text = last_picks(out, stocks)

    d, _ = twice(api, "screen", prompts.SCREEN, head(ctx, ask) + f"\n{old_text}\n\n깊게 조사할 종목을 {lim['deep_dive']}개 고르세요.\n\n후보 {len(rows)}개\n"
                 + "\n".join(candidate(s, SHORT_KEYS if ask else SCREEN_KEYS) for s in rows), prompts.SCREEN_OUT)
    chosen = {x["code"]: x for x in d["selected"] if x["code"] in by}
    todo = [(by[c], x["questions"]) for c, x in list(chosen.items())[: lim["deep_dive"]]]
    done, failed = investigate(api, src, cfg, ctx, todo, ask)
    if len(done) < min(lim["min_dossiers"], len(todo)) or not done:
        raise Stop(f"조사를 마친 종목이 {len(done)}개뿐이라 발표하지 않습니다")

    reviews, overlap = review(api, ctx, done, ask)
    d2, _ = twice(api, "decide", prompts.DECIDE, head(ctx, ask) + f"\n{old_text}\n\n추천은 최대 {lim['final_picks']}개입니다.\n\n" + packet(done)
                  + "\n\n독립 검토\n" + json.dumps({"reviews": list(reviews.values()), "overlap": overlap}, ensure_ascii=False), prompts.DECIDE_OUT)
    final = []
    for p in d2["picks"]:
        if p["code"] in done and p["code"] not in {x["code"] for x in final} and len(final) < lim["final_picks"]:
            s, ck = done[p["code"]]["stock"], done[p["code"]]["checker"]
            keys, web = ck.refs(p.pop("refs"))
            final.append({**p, **card(s), "data": keys, "web": web,
                          "unchecked": ck.loose(" ".join((p["one_line"], p["why"], p["worry"], p["entry"])), done[p["code"]]["dossier"])})
    got = {p["code"] for p in final}
    why = {x["code"]: x["why"] for x in d2["dropped"]} | {x["code"]: x["why"] for x in failed}
    passed = {x["code"]: x["why"] for x in d["passed"] if x["code"] in by}
    return {
        "kind": "picks", "headline": d2["headline"], "market_read": d2["market_read"], "overlap": overlap, "picks": final,
        "dropped": [{**card(s), "why": why.get(s["code"], "")} for s, _ in todo if s["code"] not in got],
        "passed": [{**card(s), "lenses": s.get("lenses") or [], "why": passed.get(c, "")} for c, s in by.items() if c not in chosen and (not ask or c in passed)],
        "previous": [{"name": p["name"], "market": p["market"], **(card(stocks[p["code"]]) if p["code"] in stocks else {}), **x}   # 가격은 뺀 날까지의 성적에 쓴다
                     for p in old for x in d2["previous"] if x["code"] == p["code"]], "gaps": d2["gaps"],
        "funnel": {**n, "deep": len(done), "picks": len(final)},
        "lenses": {k: {"name": v[0], "desc": v[1]} for k, v in shortlist.LENSES.items()},
        **book(cfg, ctx, done, reviews, {c: x["why"] for c, x in chosen.items()}),
    }


def study(api, src, cfg, codes: list[str], ask: str) -> dict:
    if set(codes) & set(cfg["conflict"]["maker"]):
        raise Stop("앤트로픽은 이 리서치에 쓰는 Claude 를 만든 회사라서 조사하지 않습니다")
    stocks, ctx = universe(src, cfg)
    bad = [c for c in codes if c not in stocks]
    if bad:
        raise Stop(f"자료에 없는 종목: {', '.join(bad)} (국내 종목코드 6자리나 미국 티커. 국내는 시총 1,000억 원, 미국은 500억 달러 이상만 있습니다)")
    questions = [ask] if ask else ["지금 사도 되는 가격인가?", "앞으로 6개월 안에 주가를 크게 움직일 일은 무엇인가?"]
    done, failed = investigate(api, src, cfg, ctx, [(stocks[c], questions) for c in codes], ask)
    if not done:
        raise Stop("조사를 마친 종목이 없습니다")
    reviews, overlap = review(api, ctx, done, ask)
    return {"kind": "stock", "headline": next(iter(done.values()))["dossier"]["conclusion"], "overlap": overlap, "picks": [],
            "dropped": [{**card(stocks[x["code"]]), "why": x["why"]} for x in failed], **book(cfg, ctx, done, reviews, {})}


# ------------------------------------------------------------------ 저장
def card(s: dict) -> dict:
    return {k: s[k] for k in ("code", "name", "market", "sector", "price")} | {"shares": s["shares"], "price_text": s["facts"]["price"]["text"]}


def book(cfg, ctx, done, reviews, why) -> dict:
    total = {k: sum(d["checker"].count[k] for d in done.values()) for k in ("data", "page", "link", "nofind")}
    gone = [{"code": c, **x} for c, d in done.items() for x in d["checker"].dropped]
    return {"data_at": ctx["data_at"], "bench": ctx["bench"], "market": ctx["market"],
            "stocks": {c: {**card(d["stock"]), "exchange": d["stock"]["exchange"], "lenses": d["stock"].get("lenses") or [],
                           "why_study": why.get(c, ""), "conflict": c in cfg["conflict"]["holders"],   # 화면이 이해관계 안내를 붙인다
                           "facts": d["stock"]["facts"], "dossier": d["dossier"], "review": reviews.get(c)}
                       for c, d in done.items()},
            "checks": {**total, "dropped": gone}}


def read_index(out: Path) -> dict:
    p = out / "index.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"editions": []}


def save(out: Path, ed: dict, api, ask: str, t0: float) -> str:
    out.mkdir(parents=True, exist_ok=True)
    now = now_kst()
    base = f"{now:%Y-%m-%d}" + ("-" + "-".join(ed["stocks"]) if ed["kind"] == "stock" else "")
    eid, i = base, 2
    while (out / f"{eid}.json").exists():
        eid, i = f"{base}-{i}", i + 1
    ed = {"id": eid, "at": f"{now:%Y-%m-%d %H:%M} KST", "ask": ask,
          "made_by": {"via": api.via, "models": sorted(api.models), "searches": api.searches,
                      "cost_usd": round(api.spent, 2) or None,
                      "minutes": round((time.time() - t0) / 60) or None if api.spent else None}, **ed}   # 적어 둔 답을 옮길 때는 조사 시간을 모른다
    (out / f"{eid}.json").write_text(json.dumps(ed, ensure_ascii=False, indent=1), encoding="utf-8")
    idx = read_index(out)
    idx["editions"].insert(0, {
        **{k: ed[k] for k in ("id", "kind", "at", "ask", "headline", "bench")}, "via": api.via,
        "picks": [{k: p[k] for k in ("code", "name", "market", "sector", "price", "price_text", "shares", "conviction", "action", "one_line")} for p in ed["picks"]],
        "previous": [{k: x.get(k) for k in ("code", "verdict", "price", "shares")} for x in ed.get("previous") or []],   # 성적표는 뺀 종목을 그날 가격까지만 계산한다
        "studied": [{"code": c, "name": s["name"], "market": s["market"]} for c, s in ed["stocks"].items()]})
    (out / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    return eid


def from_issue(title: str, body: str) -> tuple[list[str], str]:
    """사이트가 만들어 주는 GitHub 요청 글 → (종목코드, 질문이나 주제). 제목은 '[조사] 000660 MU' 나 '[추천] 배당을 많이 주는 종목'"""
    m = re.match(r"\s*\[(조사|추천)\]\s*(.*)", title, re.S)
    if not m:
        raise Stop("요청 글 제목은 [조사] 종목코드, 또는 [추천] 주제로 시작해야 합니다")
    if m[1] == "추천":
        return [], f"{m[2]} {body}"
    codes = re.findall(r"[0-9A-Z.\-]+", m[2].upper())
    if not codes:
        raise Stop("조사할 종목코드가 제목에 없습니다")
    return codes, body


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AI 리서치")
    ap.add_argument("--codes", default="", help="이 종목만 조사(쉼표로 구분, 최대 3개). 비우면 새 추천을 만든다")
    ap.add_argument("--ask", default="", help="조사 주제나 질문")
    ap.add_argument("--title", default="", help="GitHub 요청 글의 제목. 주면 --codes 대신 쓴다")
    ap.add_argument("--weekly", action="store_true", help="매주 예약 실행: 설정에서 껐거나 API 키가 없으면 조용히 넘어간다")
    ap.add_argument("--result", default="", help="결과 한마디를 적을 파일(요청 글에 답으로 단다)")
    ap.add_argument("--src", default="", help="숫자 자료 위치(주소나 폴더). 비우면 config/research.yaml 의 source")
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "research"))
    ap.add_argument("--replay", default="", help="Claude 를 부르지 않고 이 폴더에 적어 둔 답을 쓴다")
    ap.add_argument("--dry", action="store_true", help="숫자 선별 결과만 출력")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    cfg = yaml.safe_load((ROOT / "config" / "research.yaml").read_text(encoding="utf-8"))
    src, out, t0 = facts.Source(args.src or cfg["source"]), Path(args.out), time.time()

    def end(code: int, text: str) -> int:
        (log.error if code else log.info)(text)
        if args.result:
            Path(args.result).write_text(text + "\n", encoding="utf-8")
        return code

    if not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ.pop("ANTHROPIC_API_KEY", None)   # GitHub 은 없는 비밀값을 빈 글자로 넘긴다
        if args.weekly:
            return end(0, "ANTHROPIC_API_KEY 가 없어 이번 주 조사를 건너뜁니다")
    if args.weekly and not cfg["weekly"]:
        return end(0, "매주 실행이 꺼져 있습니다(config/research.yaml 의 weekly)")
    if args.dry:
        rows, n = shortlist.build(universe(src, cfg)[0], cfg["shortlist"])
        print(n, *[candidate(s, SCREEN_KEYS) for s in rows], sep="\n")
        return 0
    api = Replay(args.replay) if args.replay else Claude(cfg)
    try:
        codes, ask = from_issue(args.title, args.ask) if args.title else (args.codes.replace(",", " ").split(), args.ask)
        codes, ask = list(dict.fromkeys(codes)), " ".join(ask.split())[:500]
        if len(codes) > 3:
            raise Stop("한 번에 3종목까지 조사합니다")
        ed = study(api, src, cfg, codes, ask) if codes else picks(api, src, cfg, out, ask)
    except Stop as e:
        return end(4, f"발표하지 않았습니다: {e} (쓴 비용 약 ${api.spent:.2f})")
    except anthropic.APIError as e:
        return end(5, f"Claude API 오류({type(e).__name__}): {e} (쓴 비용 약 ${api.spent:.2f})")
    except TypeError as e:
        if "authentication" not in str(e):      # 키가 없으면 SDK 가 보내기 전에 TypeError 를 낸다
            raise
        return end(5, "Claude API 키가 없습니다. GitHub 은 저장소 Secrets 의 ANTHROPIC_API_KEY, 내 PC 는 같은 이름의 환경변수가 필요합니다(docs/RESEARCH.md)")
    eid = save(out, ed, api, ask, t0)
    missed = "".join(f"\n{x['name']}: {x['why']}" for x in ed["dropped"]) if ed["kind"] == "stock" else ""
    return end(0, f"{ed['headline']}\n\n보고서: {cfg['source'].removesuffix('/data')}/#/ai/{eid}\n종목 {len(ed['stocks'])}개를 조사했고, 비용은 약 ${api.spent:.2f}입니다.{missed}")


if __name__ == "__main__":
    sys.exit(main())
