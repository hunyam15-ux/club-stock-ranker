"""AI 추천을 기본형에 넣는 규칙: research/ 가 저장한 회차를 읽어 무엇을 얼마나 담고 무엇을 뺄지 정한다. 나머지 자리를 채우는 것은 strategy.py.

- AI 가 고른 종목도 다른 종목과 같은 점수표에 같은 점수로 들어 있다(strategy.py). 여기서는 등급 자리에 AI 의 의견을 적고(mark), 자리를 정한다.
- 가장 최근 추천(주제 없이 뽑은 것)에서 '나눠서 사기'로 고른 종목은 확신에 따라 정해진 자리만큼 먼저 담는다.
- '기다리기'로 고른 종목과, 조사하고 나서 뺀 종목은 점수가 높아도 담지 않는다.
- 조사하지 않고 첫 단계에서 넘긴 종목(passed, 2027-01-01 회차까지만 있다)은 막지 않는다. 다른 종목처럼 점수를 따른다.
- 종목 하나를 따로 조사한 결과가 '기다리기'나 '피하기'여도 담지 않는다. 같은 종목의 의견이 여럿이면 가장 최근 것을 따른다.
- 주제를 정해 뽑은 추천은 쓰지 않는다. 오래된(max_age_days) 추천과 조사도 쓰지 않는다."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .scoring import GRADES
from .util import log, round_sum

SEAT = "AI 추천"          # 이 자리에 담긴 종목의 bucket 이자 점수표의 등급 이름
WAIT, DROP = "AI 기다리기", "AI가 뺌"
SHOW = ("code", "name", "market", "action", "conviction", "horizon", "one_line", "why", "worry", "entry", "price", "price_text", "shares")
NO = {"wait": (WAIT, "기다리기로"), "avoid": (DROP, "피하기로")}


def load(folder: Path, st: dict, investable: float, today: datetime) -> dict | None:
    """st: 설정의 strategy. investable: 주식 몫(%). 추천이 하나도 없거나 꺼 두었으면 None.
    picks[].weight 는 담을 비중(%)이고 기다리는 종목은 0 이다. off 는 추천대로 담지 못한 이유. out: {담지 않을 종목코드: {label: 점수표에 적을 말, why: 이유}}"""
    rule = st.get("ai_picks") or {}
    if not rule.get("enabled") or not (folder / "index.json").exists():
        return None

    def read(name):
        return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))

    def fresh(e):
        return (today.replace(tzinfo=None) - datetime.strptime(e["at"][:10], "%Y-%m-%d")).days <= rule["max_age_days"]
    eds = read("index")["editions"]                  # 최신이 앞
    top = next((e for e in eds if e["kind"] == "picks" and not e.get("ask")), None)
    if not top:
        return None
    want, out, ed = {}, {}, read(top["id"]) if fresh(top) else {"picks": []}
    unit = investable / st["core_satellite"]["core_size"]
    for x in ed.get("previous") or []:
        if x["verdict"] == "drop":
            out[x["code"]] = {"label": DROP, "why": f"AI가 지난 추천에서 뺌 — {x['why']}"}
    for x in ed.get("dropped") or []:
        out[x["code"]] = {"label": DROP, "why": f"AI가 조사하고 뺌 — {x['why']}"}
    for p in ed["picks"]:
        out.pop(p["code"], None)
        if p["action"] == "split":
            want[p["code"]] = unit * rule["seats"][p["conviction"]]
        else:
            out[p["code"]] = {"label": WAIT, "why": f"AI가 기다리기로 함 — {p['entry']}"}

    late = {}                                        # 추천한 뒤에 따로 조사해서 생각이 바뀐 종목
    for e in eds:
        if e["kind"] != "stock" or not fresh(e):
            continue
        for c, x in read(e["id"])["stocks"].items():
            if c in late or (e["at"] < top["at"] and (c in want or c in out)):       # 더 나중에 나온 의견이 있다
                continue
            no = NO.get(x["dossier"]["stance"])
            late[c] = f"AI가 조사하고 {no[1]} 함 — {x['dossier']['conclusion']}" if no else None
            out.pop(c, None)
            if no:
                want.pop(c, None)
                out[c] = {"label": no[0], "why": late[c]}

    shrink = min(1.0, investable / sum(want.values())) if want else 1.0      # 추천만으로 주식 몫을 넘으면 같은 비율로 줄인다
    want = round_sum({c: v * shrink for c, v in want.items()})
    log.info("AI 추천 %s: 담을 종목 %s · 빼는 종목 %d", top["id"], want, len(out))
    return {"id": top["id"], "at": top["at"], "max_age_days": rule["max_age_days"], "old": not fresh(top),
            "picks": [{**{k: p.get(k) for k in SHOW}, "weight": want.get(p["code"], 0), "off": late.get(p["code"])} for p in ed["picks"]],
            "out": out}


def seats(ai: dict | None) -> dict[str, float]:
    """{담을 종목코드: 비중}"""
    return {p["code"]: p["weight"] for p in (ai or {}).get("picks", []) if p["weight"] > 0}


def mark(ai: dict | None, stocks: list[dict]) -> None:
    """점수표의 등급 자리에 AI 의 의견을 적는다. 점수와 순위는 그대로 둔다 → 담은 종목이 '관망'이나 '비쌈'으로, 빼기로 한 종목이 '매수 후보'로 보이는 일이 없다"""
    for s in stocks:
        sc, no = s["score"], (ai or {}).get("out", {}).get(s["code"])
        if s.get("bucket") == SEAT:
            grade, label, why = "green", SEAT, "AI가 조사해서 고름"
        elif no:
            grade, label, why = "white", no["label"], no["why"]
        else:
            continue
        rest = [sc.get("why"), (sc.get("reason") or "").split(" / ")[-1] if sc.get("reason") != sc.get("why") else ""]
        sc.update(grade=grade, grade_emoji=GRADES[grade]["emoji"], grade_label=label, why=why, reason=" / ".join(x for x in (why, *rest) if x))


def settle(ai: dict | None, stocks: list[dict]) -> dict | None:
    """화면에 넘길 값: 정말로 담긴 비중으로 맞춘다. 그날 자료를 받지 못한 종목은 담지 못하고, 그 자리는 점수로 채워져 있다"""
    if not ai:
        return None
    got = {s["code"]: s["weight_pct"] for s in stocks if s.get("weight_pct")}
    picks = [{**p, "weight": got.get(p["code"], 0), "off": p["off"] or (None if p["code"] in got or not p["weight"] else "이번 갱신에서 자료를 받지 못해 담지 못함")} for p in ai["picks"]]
    return {**{k: v for k, v in ai.items() if k != "out"}, "picks": picks}
