"""AI 조사를 점수로 바꾸는 규칙: research/ 가 저장한 회차를 읽어 종목마다 AI 점수(0~100)를 매기고, 담지 않을 종목을 가려낸다. 기본점수와 섞는 것은 strategy.pick_scores.

- AI 점수 = 결론의 점수 + 네 항목(실적 전망·가격 부담·위험·앞으로의 일정, 1~5점이고 3점이 보통) + 독립 검토 의견 + 근거의 질. 숫자는 config 의 strategy.ai_picks.
- 네 항목은 독립 검토자가 매긴다(회차의 review.grades). 그 전에 나온 회차는 나중에 따로 채점한 grades.json 의 stocks 를 쓴다(지난 회차 파일은 고치지 않는다).
- 같은 보고서를 한 기준으로 다시 채점했으면(grades.json 의 again) 그것이 먼저다.
- 2027-01-02 사용자 결정: AI 추천에 자리를 먼저 떼어 주지 않는다. AI 점수와 기본점수를 반반 섞은 점수 순서 하나로 담는다.
- 결론이 '기다리기'인 종목은 점수가 되면 절반(wait_share)만 담는다. '피하기'인 종목과 조사하고 추천에서 뺀 종목은 섞은 점수가 높아도 담지 않는다.
- 같은 종목의 의견이 여럿이면 가장 최근 것을 따른다. 지난 추천을 새로 뽑을 때 뺐으면, 다시 조사하지 못했어도 뺀 것으로 본다.
- 조사하지 않고 첫 단계에서 넘긴 종목(passed, 2027-01-01 회차까지만 있다)은 조사하지 않은 종목이다.
- 주제를 정해 뽑은 추천은 쓰지 않는다. 오래된(max_age_days) 조사도 쓰지 않는다."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .scoring import GRADES
from .util import log

SEAT = "AI 추천"          # 추천해서 담긴 종목의 bucket 이자 점수표의 등급 이름
BUY = "AI 사도 됨"
WAIT, DROP = "AI 기다리기", "AI가 뺌"
SHOW = ("code", "name", "market", "action", "conviction", "horizon", "one_line", "why", "worry", "entry", "price", "price_text", "shares")
PARTS = ("earn", "price", "risk", "plan")      # 실적 전망 · 가격 부담 · 위험 · 앞으로의 일정. 높을수록 사기 좋은 쪽
NO = {"wait": (WAIT, "기다리기로"), "avoid": (DROP, "피하기로")}


def points(act: str, review: dict | None, grades: dict | None, rule: dict) -> dict:
    """조사 하나 → AI 점수와 그 내역. act: high·mid·low(추천의 확신) · buy(사도 됨) · wait(기다리기, 추천에서 뺌) · avoid(피하기)"""
    r, g = review or {}, {k: grades[k]["n"] for k in PARTS if k in (grades or {})}
    ev = r.get("reliability")
    add = {"parts": sum(n - 3 for n in g.values()) * rule["part_step"], "review": rule["review"].get(r.get("stance"), 0),
           "evidence": 0 if ev is None else rule["evidence"]["good"] if ev >= 4 else rule["evidence"]["weak"] if ev <= 2 else 0}
    base = rule["base"][act]
    return {"score": max(0, min(100, base + sum(add.values()))), "act": act, "base": base, "add": add, "grades": g}


def load(folder: Path, st: dict, today: datetime) -> dict | None:
    """st: 설정의 strategy. 조사가 하나도 없거나 꺼 두었으면 None.
    scores: {종목코드: points() + 회차 id}. out: {온전히 담지 않을 종목코드: {label: 점수표에 적을 말, why: 이유, share: 담는 몫(0 이면 담지 않음)}}. picks: 가장 최근 추천(주제 없이 뽑은 것)"""
    rule = st.get("ai_picks") or {}
    if not rule.get("enabled") or not (folder / "index.json").exists():
        return None

    def read(name):
        return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))

    def fresh(e):
        return (today.replace(tzinfo=None) - datetime.strptime(e["at"][:10], "%Y-%m-%d")).days <= rule["max_age_days"]
    eds = [e for e in read("index")["editions"] if e["kind"] == "stock" or not e.get("ask")]                  # 최신이 앞
    if not eds:
        return None
    top = next((e for e in eds if e["kind"] == "picks"), None)
    gr = read("grades") if (folder / "grades.json").exists() else {}
    later, again = gr.get("stocks") or {}, gr.get("again") or {}
    scores, out, gone, picks = {}, {}, {}, []
    for e in eds:
        if not fresh(e):
            continue
        ed = read(e["id"])
        chosen, dropped = {p["code"]: p for p in ed.get("picks") or []}, {x["code"]: x["why"] for x in ed.get("dropped") or []}
        if e is top:
            picks = ed["picks"]
        for c, x in ed["stocks"].items():
            if c in scores:                              # 더 나중에 나온 의견이 있다
                continue
            p, stance, d = chosen.get(c), x["dossier"]["stance"], x["dossier"]["conclusion"]
            if c in gone:
                act, no = "wait", (DROP, gone[c])
            elif p and p["action"] == "split":
                act, no = p["conviction"], None
            elif p:
                act, no = "wait", (WAIT, f"AI가 기다리기로 함 — {p['entry']}")
            elif e["kind"] == "picks":
                act, no = "avoid" if stance == "avoid" else "wait", (DROP, f"AI가 조사하고 뺌 — {dropped.get(c) or d}")
            else:
                act, no = stance, (NO[stance][0], f"AI가 조사하고 {NO[stance][1]} 함 — {d}") if stance in NO else None
            scores[c] = {**points(act, x.get("review"), again.get(e["id"], {}).get(c) or (x.get("review") or {}).get("grades") or later.get(e["id"], {}).get(c), rule), "id": e["id"]}
            if no:
                out[c] = {"label": no[0], "why": no[1], "share": rule.get("wait_share", 0) if no[0] == WAIT else 0}
        for x in ed.get("previous") or []:
            if x["verdict"] == "drop" and x["code"] not in scores:
                gone.setdefault(x["code"], f"AI가 지난 추천에서 뺌 — {x['why']}")
    log.info("AI 점수 %d종목 · 절반만 담거나 담지 않는 종목 %d", len(scores), len(out))
    return {"id": top and top["id"], "at": top and top["at"], "max_age_days": rule["max_age_days"], "old": bool(top) and not fresh(top),
            "picks": [{k: p.get(k) for k in SHOW} for p in picks], "scores": scores, "out": out}


def attach(ai: dict | None, stocks: list[dict]) -> None:
    """점수를 매기기 전에 종목마다 AI 점수를 달아 준다 → strategy.pick_scores 가 기본점수와 섞는다"""
    for s in stocks:
        s["ai_score"] = (ai or {}).get("scores", {}).get(s["code"])


def picked(s: dict) -> bool:
    """AI 가 '나눠서 사기'로 추천한 종목인가"""
    return (s["pick"].get("ai") or {}).get("act") in ("high", "mid", "low")


def mark(ai: dict | None, stocks: list[dict]) -> None:
    """점수표의 등급 자리에 AI 의 의견을 적는다. 점수로 담을 수 없는 종목(관망)은 추천이었어도 그대로 둔다 → 담은 종목이 '관망'으로, 빼기로 한 종목이 '매수 후보'로 보이는 일이 없다"""
    for s in stocks:
        sc, no, a = s["score"], (ai or {}).get("out", {}).get(s["code"]), (s.get("pick") or {}).get("ai")
        if no:
            grade, label, why = "yellow" if no["share"] and sc["grade"] in ("green", "yellow") else "white", no["label"], no["why"]
        elif a and sc["grade"] in ("green", "yellow"):
            grade, label, why = "green", *((SEAT, "AI가 조사해서 고름") if picked(s) else (BUY, "AI가 조사하고 사도 된다고 봄"))
        else:
            continue
        rest = [sc.get("why"), (sc.get("reason") or "").split(" / ")[-1] if sc.get("reason") != sc.get("why") else ""]
        sc.update(grade=grade, grade_emoji=GRADES[grade]["emoji"], grade_label=label, why=why, reason=" / ".join(x for x in (why, *rest) if x))


def settle(ai: dict | None, stocks: list[dict], logs: list[dict] = ()) -> dict | None:
    """화면에 넘길 값: 추천마다 실제로 담긴 비중(weight)과, 담지 못했으면 그 이유(off). logs: 국내와 해외 포트폴리오의 log"""
    if not ai:
        return None
    here, why = {s["code"]: s.get("weight_pct") or 0 for s in stocks}, {e["code"]: e["why"] for e in logs if e["status"] == "out"}
    why.update({s["code"]: s["score"].get("why") for s in stocks if s["score"].get("grade") in ("white", "red")})      # 점수가 모자란 종목은 포트폴리오의 log 에 없을 수 있다

    def off(p):
        c = p["code"]
        if here.get(c) or (p["action"] != "split" and c in ai["out"]):
            return None
        return ai["out"][c]["why"] if c in ai["out"] else "이번 갱신에서 자료를 받지 못해 담지 못함" if c not in here else why.get(c) or "점수가 더 높은 종목으로 자리가 참"
    return {**{k: v for k, v in ai.items() if k not in ("out", "scores")}, "picks": [{**p, "weight": here.get(p["code"], 0), "off": off(p)} for p in ai["picks"]]}
