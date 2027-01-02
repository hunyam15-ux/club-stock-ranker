"""점수는 하나: 화면의 점수·등급·순위와 포트폴리오, AI 조사 순서가 같은 점수, 같은 조건을 쓴다 (실제 설정 파일 그대로)"""
import copy
from pathlib import Path

import yaml

from collector import strategy, thesis, us

CFG = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "scoring.yaml").read_text(encoding="utf-8"))
SEL = CFG["strategy"]["selection"]
# 아래 시험이 쓰는 규칙. config 의 숫자를 바꿔도 시험은 그대로여야 한다(시험이 깨지면 사이트 갱신이 멈춘다)
MINUS = {"size": {"big": 10000, "per": 10, "max": 20}, "value": {"need": 40, "per": 1, "max": 40}, "target": {"need": 10, "per": 0.5, "max": 20}, "trend": {"per": 1, "max": 10}}
RULE = {**SEL, "minus": MINUS, "ai": None, "min_score": 55, "green_score": 65, "cut": None, "value_slots": None, "focus": {"temperature": 5, "min_pct": 2}}
MY = {**CFG, "strategy": {**CFG["strategy"], "selection": RULE}}


def stock(code, mcap=50000, ep=0.08, up=40, gr=60, mom=0.3, gap=10, **k):
    return {"code": code, "name": code, "mcap_eok": mcap, "small": mcap < 10000, "vol_annual": 40, "sector": "s" + code, "ep": ep, "bp": ep * 8, "fcfy": ep, "mom": mom, "ret_3m": mom * 30, "growth": gr,
            "masters": {"ratio": 0.5}, "fscore": {"score": 6, "known": 8}, "trend_break": gap < 0, "gap200": gap, "target_source": "보수적 목표가",
            "score": {"total": 10.0, "grade": "red", "grade_emoji": "", "grade_label": "", "quality_fails": [], "upside_pct": up, "flags": ["예전 점수"]}, **k}


def crowd():
    """평범한 20종목 + 특징이 뚜렷한 종목들"""
    st = [stock(f"n{i}", ep=0.05 + i / 400, gr=30 + i, mom=i / 100) for i in range(20)]
    return st + [stock("hot_dear", ep=0.001, gr=99, mom=2.0, up=-45), stock("over", ep=0.09, up=-8, gr=98, mom=1.9), stock("fallen", ep=0.083, gr=96, mom=1.7, gap=-4), stock("star", ep=0.09, gr=95, mom=1.6),
                 stock("tiny", mcap=7000, ep=0.09, gr=99, mom=2.1), stock("dust", mcap=1000, ep=0.09, gr=70, mom=0.5), stock("weak", ep=0.09, gr=1, mom=-0.3)]


def scored(sel=RULE, st=None):
    st = st or crowd()
    strategy.unify(st, sel)
    return st, {s["code"]: s for s in st}


def test_label_and_portfolio_never_disagree():
    """2027-01-01 사용자 지적: '비싸다'고 표시한 종목이 포트폴리오에 큰 비중으로 들어가면 안 된다"""
    st, by = scored()
    g = {c: s["score"]["grade"] for c, s in by.items()}
    assert g["hot_dear"] == "red" and "비싼 편(가치" in by["hot_dear"]["score"]["why"] and g["weak"] == "white" and g["star"] == "green"
    assert all(s["score"]["total"] == s["pick"]["score"] and s["score"]["screen"] == 10.0 and not s["score"]["flags"] for s in st)
    port = strategy.portfolio_weights(st, 20, MY, prev={"hot_dear", "weak"})          # 전에 담은 종목도 봐주지 않는다
    held = [s for s in st if s["weight_pct"]]
    assert held and all(s["score"]["grade"] in ("green", "yellow") and s["pick"]["score"] >= 55 for s in held) and {"star", "tiny"} <= {s["code"] for s in held}
    assert [s["code"] for s in sorted(held, key=lambda s: -s["weight_pct"])] == [s["code"] for s in sorted(held, key=lambda s: -s["score"]["total"])]      # 점수가 높을수록 비중이 크다
    for e in port["log"]:       # 담지 않은 이유가 화면의 이유와 같다
        assert e["status"] == "in" or "이미 참" in e["why"] or "% 미만" in e["why"] or by[e["code"]]["score"]["why"].startswith(e["why"])


def test_conditions_take_points_off_instead_of_shutting_out():
    """2027-01-01 사용자 결정: 시총·200일 평균·목표가 때문에 점수표에서 아예 빠지는 종목이 없다. 벗어난 만큼만 깎는다"""
    def off(**kw):
        s = stock("x", **kw)
        s["pick"] = {"value": kw.get("value", 60)}
        return {c["k"]: c["pts"] for c in strategy.checks(s, RULE)}
    assert off() == {"size": 0, "value": 0, "target": 0, "trend": 0}
    assert [off(mcap=m)["size"] for m in (10000, 9000, 5000, 2500, 1000)] == [0, 1.5, 10, 20, 20]                 # 절반이 될 때마다 10점, 20점까지
    assert [off(up=u)["target"] for u in (10, 0, -8, -60, None)] == [0, 5, 9, 20, 0]
    assert [off(gap=g)["trend"] for g in (0, -4, -33, None) if g is not None] == [0, 4, 10]
    assert [off(value=v)["value"] for v in (40, 25, 0)] == [0, 15, 40]
    plain, by = scored({**RULE, "minus": None})[1], scored()[1]
    for c, s in by.items():
        took = sum(x["pts"] for x in s["pick"].get("minus") or [])
        assert abs(max(0, plain[c]["pick"]["score"] - took) - s["pick"]["score"]) < 0.11, c                         # 점수 = 네 항목 − 깎은 점수
        assert s["score"]["why"].count("−") == len(s["pick"].get("minus") or []) and {k: s["pick"][k] for k in ("quality", "value", "growth")} == {k: plain[c]["pick"][k] for k in ("quality", "value", "growth")}
    assert by["over"]["score"]["grade"] in ("green", "yellow") and by["fallen"]["pick"]["minus"] == [{"k": "trend", "pts": 4, "note": "200일 평균보다 4.0% 낮음"}]


def test_small_companies_are_measured_on_the_same_ruler():
    """작은 회사가 섞여도 큰 회사의 점수는 그대로이고, 작은 회사는 큰 회사 줄에 끼워 넣었을 때의 자리로 잰다"""
    only_big = scored(st=[s for s in crowd() if not s["small"]])[1]
    by = scored()[1]
    assert all(by[c]["pick"] == s["pick"] for c, s in only_big.items())
    assert by["tiny"]["pick"]["growth"] > 95 and by["tiny"]["pick"]["minus"][0] == {"k": "size", "pts": 5.1, "note": "시총 7,000억 원(1조 원 미만)"} and by["dust"]["pick"]["minus"][0]["pts"] == 20


def test_ai_score_is_half():
    """점수 = 기본점수와 AI 점수의 평균. 조사하지 않은 종목의 AI 점수는 가운데 값이라, 조사를 안 했다고 유리하지 않다"""
    plain, st = scored({**RULE, "ai": None})[1], crowd()
    for s in st:
        s["ai_score"] = {"score": 90, "act": "mid"} if s["code"] == "weak" else {"score": 20, "act": "wait"} if s["code"] == "star" else None
    by = scored({**RULE, "ai": {"weight": 0.5, "blank": 50}}, st)[1]
    for c, s in by.items():
        k, own = s["pick"], plain[c]["pick"]["score"]
        assert k["base"] == own and abs(k["score"] - (own + {"weak": 90, "star": 20}.get(c, 50)) / 2) < 0.11
        assert ("ai" in k) == (c in ("weak", "star"))
    k = by["star"]["pick"]
    assert set(SEL["weights"]) == {"growth", "flow", "quality", "value"} and "flow" in k


def test_blank_numbers_are_not_a_free_pass():
    st = crowd() + [stock("blank", ep=0.09, gr=None, mom=2.0, masters=None, fscore=None), *(stock(c, per=None, pbr=1.5, _fin_rows=[{"ni_parent": ni}]) for c, ni in (("loss", -1e11), ("no_per", 1e11)))]
    for s in st[-2:]:
        for k in ("ep", "bp", "fcfy"):
            s.pop(k)
    by = scored(st=st)[1]
    assert by["blank"]["pick"]["growth"] == 30 and by["blank"]["pick"]["quality"] < 65                # 자료가 없으면 30점
    assert by["loss"]["pick"]["value"] <= by["no_per"]["pick"]["value"] - 5                           # 적자는 빈칸이 아니라 가장 비싼 값으로 본다


def test_condition_list_on_the_stock_page_is_the_same_rule():
    st, by = scored()
    for s in st:
        steps = thesis.process(s, RULE)
        assert [x["pts"] for x in steps if x["pts"]] == [x["pts"] for x in s["pick"].get("minus") or []] and all(x["ok"] == (not x["pts"]) for x in steps[:-1])
        assert steps[-1] == {"name": "점수 55점 이상", "pts": 0, "ok": s["pick"]["score"] >= 55, "note": f"{s['pick']['score']:g}점"}


def test_reasons_read_well():
    def say(k, **kw):
        s = stock("x", **kw)
        s["pick"] = {"value": 60}
        return next(c["note"] for c in strategy.checks(s, RULE) if c["k"] == k)
    assert [say("target", up=u) for u in (-96, -20, -0.4, 4, None)] == ["목표가의 25배", "목표가보다 25% 비쌈", "목표가보다 0.4% 비쌈", "목표가까지 4.0% 남음", "목표가를 계산할 자료가 없음"]
    assert say("target", up=-20, target_source="내재가치(적정가)").startswith("적정가보다")
    assert say("size", mcap_usd=3e10) == "시총 300억 달러(1조 달러 미만)" and say("size") == "시총 5조 원" and say("trend", gap=12.3) == "200일 평균보다 12% 높음"


def test_overseas_uses_the_same_rule_with_its_own_numbers():
    c = us.config_for(CFG)["strategy"]["selection"]
    assert c["minus"] == {"size": {**SEL["minus"]["size"], "big": CFG["overseas"]["big_mcap_busd"] * 10}} and c["ai"] == SEL["ai"]
    assert SEL["minus"]["size"]["big"] == SEL["min_mcap_eok"]                       # 국내 설정은 그대로 남아 있다
    assert us.config_for({**CFG, "strategy": {**CFG["strategy"], "selection": {**SEL, "minus": None}}})["strategy"]["selection"]["minus"] is None


def test_old_cut_rules_still_work_for_comparison():
    """과거 성적의 '직전 방식'은 조건에 안 맞으면 아예 뺀다"""
    sel = copy.deepcopy(RULE) | {"cut": {"small": True, "value": 40, "trend": True, "exempt": {"value": 70, "quality": 50}}}
    by = scored(sel)[1]
    assert [by[c]["score"]["grade"] for c in ("tiny", "hot_dear", "fallen", "star")] == ["white", "red", "white", "green"]
