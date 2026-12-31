"""점수는 하나: 화면의 점수·등급·순위와 포트폴리오가 같은 점수, 같은 조건을 쓴다 (실제 설정 파일 그대로)"""
from pathlib import Path

import yaml

from collector import strategy, thesis

CFG = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "scoring.yaml").read_text(encoding="utf-8"))


def stock(code, mcap=50000, ep=0.08, up=40, gr=60, mom=0.3, below=False, **k):
    return {"code": code, "name": code, "mcap_eok": mcap, "vol_annual": 40, "sector": "s" + code, "ep": ep, "bp": ep * 8, "fcfy": ep, "mom": mom, "ret_3m": mom * 30, "growth": gr,
            "masters": {"ratio": 0.5}, "fscore": {"score": 6, "known": 8}, "trend_break": below, "gap200": -5 if below else 10, "target_source": "보수적 목표가",
            "score": {"total": 10.0, "grade": "red", "grade_emoji": "", "grade_label": "", "quality_fails": [], "upside_pct": up, "flags": ["예전 점수"]}, **k}


def crowd():
    """평범한 20종목 + 특징이 뚜렷한 종목들"""
    st = [stock(f"n{i}", ep=0.05 + i / 400, gr=30 + i, mom=i / 100) for i in range(20)]
    return st + [stock("hot_dear", ep=0.001, gr=99, mom=2.0), stock("over", ep=0.09, up=-8, gr=98, mom=1.9), stock("near", ep=0.09, up=4, gr=97, mom=1.8), stock("fallen", ep=0.083, gr=96, mom=1.7, below=True),
                 stock("cheap_fallen", ep=0.30, gr=95, mom=0.5, below=True, fscore={"score": 8, "known": 8}), stock("star", ep=0.09, gr=95, mom=1.6), stock("tiny", mcap=3000, ep=0.09, gr=99, mom=2.1), stock("weak", ep=0.09, gr=1, mom=-0.3)]


def test_one_score_and_expensive_stocks_never_get_in():
    """2027-01-01 사용자 지적: '비싸다'고 표시한 종목이 포트폴리오에 큰 비중으로 들어가면 안 된다"""
    st = crowd()
    sel = CFG["strategy"]["selection"]
    strategy.unify(st, sel)
    by = {s["code"]: s for s in st}
    g = {c: s["score"]["grade"] for c, s in by.items()}
    assert g["hot_dear"] == "red" and "가치" in by["hot_dear"]["score"]["why"]
    assert g["over"] == "red" and "목표가보다" in by["over"]["score"]["why"]
    assert g["near"] == "white" and g["fallen"] == "white" and "200일" in by["fallen"]["score"]["why"] and g["weak"] == "white"
    assert g["cheap_fallen"] in ("green", "yellow") and g["star"] == "green"          # 싸고 튼튼하면 200일 평균 아래여도 후보
    assert g["tiny"] == "yellow" and "1조 원 미만" in by["tiny"]["score"]["why"] and by["tiny"]["pick"]["growth"] > 95
    assert all(s["score"]["total"] == s["pick"]["score"] and s["score"]["screen"] == 10.0 and not s["score"]["flags"] for s in st)
    port = strategy.portfolio_weights(st, 20, CFG)
    held = [s for s in st if s["weight_pct"]]
    assert held and all(s["score"]["grade"] in ("green", "yellow") for s in held) and {"star", "cheap_fallen"} <= {s["code"] for s in held}
    assert [s["code"] for s in sorted(held, key=lambda s: -s["weight_pct"])] == [s["code"] for s in sorted(held, key=lambda s: -s["score"]["total"])]      # 점수가 높을수록 비중이 크다
    out = {e["code"]: e["why"] for e in port["log"] if e["status"] == "out"}
    assert all(out[c] == by[c]["score"]["why"] for c in ("hot_dear", "over", "near", "fallen"))      # 화면의 이유와 탈락 이유가 같다
    steps = {c: thesis.process(by[c], CFG) for c in by}
    assert all(all(x["ok"] for x in steps[s["code"]]) for s in held) and not all(x["ok"] for x in steps["over"]) and not steps["tiny"][0]["ok"]


def test_held_stocks_get_no_exception():
    """전에 담은 종목이라도 목표가에 가까워 새로 사기 늦었으면 포트폴리오에 남겨 두지 않는다"""
    st = crowd()
    strategy.unify(st, CFG["strategy"]["selection"])
    strategy.portfolio_weights(st, 20, CFG, prev={"near", "over", "fallen"})
    by = {s["code"]: s for s in st}
    assert all(by[c]["weight_pct"] == 0 for c in ("near", "over", "fallen"))


def test_penalty_below_the_200_day_line_is_inside_the_score():
    import copy
    sel = copy.deepcopy(CFG["strategy"]["selection"])
    a, b = crowd(), crowd()
    strategy.unify(a, {**sel, "trend_penalty": 0})
    strategy.unify(b, {**sel, "trend_penalty": 3})
    for x, y in zip(a, b):
        assert round(x["score"]["total"] - y["score"]["total"], 1) == (3 if x["trend_break"] else 0)


def test_reasons_read_well():
    s = {**stock("x"), "pick": {"score": 80, "value": 60, "quality": 60}}
    sel = CFG["strategy"]["selection"]
    say = lambda up: strategy.blocked({**s, "score": {**s["score"], "upside_pct": up}}, sel)  # noqa: E731
    assert say(-96)[1].endswith("의 25배") and "보다 25% 높음" in say(-20)[1] and say(-0.4)[1].endswith("에 이미 닿음") and say(4)[0] == "white" and say(40) is None
