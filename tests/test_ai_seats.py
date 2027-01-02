"""AI 조사를 점수로 바꾸는 규칙. 설정과 회차는 여기서 만든 것을 쓴다(실제 추천이나 설정이 바뀌어도 시험은 그대로여야 한다)"""
import copy
import json
from datetime import datetime

import pytest
import yaml

from collector import aipicks, strategy
from collector import main as M

from .test_pipeline import install

CFG = yaml.safe_load((M.ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))
CFG["strategy"]["core_satellite"].update(core_size=8)
CFG["strategy"]["selection"].update(min_score=0, value_slots=None, cut=None, focus={"temperature": 5, "min_pct": 2})
RULE = {"enabled": True, "base": {"high": 90, "mid": 80, "buy": 70, "low": 60, "wait": 35, "avoid": 15}, "part_step": 3, "review": {"support": 5, "conditional": 0, "oppose": -10}, "evidence": {"good": 5, "weak": -5}, "max_age_days": 90}
CFG["strategy"]["ai_picks"] = RULE
TODAY = datetime(2027, 1, 20)


@pytest.fixture(autouse=True)
def fixed_scores(monkeypatch):
    monkeypatch.setattr(strategy, "pick_scores", lambda *a, **k: None)      # 점수는 아래에서 직접 적는다


def rec(code, score, grade="green", **kw):
    return {"code": code, "name": "회사" + code, "group": code, "sector": "업종" + code, "mcap_eok": 1e6, "price": 100.0, "vol_annual": 30,
            "pick": {"score": score, "value": 60, "quality": 60}, "score": {"total": score, "grade": grade, "why": "", "quality_fails": []}, **kw}


def market(tag, n=12):
    """점수가 1점씩 낮아지는 후보. 국내는 K0, K1…, 미국은 U0, U1…"""
    return [rec(f"{tag}{i}", 80 - i) for i in range(n)]


def pick(code, action="split", conviction="mid"):
    return {"code": code, "name": "회사" + code, "market": "US" if code[0] == "U" else "KR", "action": action, "conviction": conviction, "horizon": "1년", "one_line": "", "why": "", "worry": "",
            "entry": "실적을 보고", "price": 100.0, "price_text": "100", "shares": 1}


def why(*codes):
    return [{"code": c, "why": f"{c} 이유"} for c in codes]


def write(folder, *editions):
    """editions: 오래된 것부터"""
    folder.mkdir(exist_ok=True)
    for e in editions:
        (folder / f"{e['id']}.json").write_text(json.dumps(e, ensure_ascii=False), encoding="utf-8")
    (folder / "index.json").write_text(json.dumps({"editions": [{k: e[k] for k in ("id", "kind", "at", "ask")} for e in reversed(editions)]}), encoding="utf-8")
    return folder


def picks(id, L, ask="", **kw):
    return {"id": id, "kind": "picks", "at": f"{id[:10]} 09:00 KST", "ask": ask, "picks": L, "dropped": [], "passed": [], "previous": [], "stocks": {}, **kw}


def dossiers(*codes):
    return {c: {"dossier": {"stance": "buy", "conclusion": f"{c} 결론"}} for c in codes}


def study(day, code, stance):
    return {"id": f"{day}-{code}", "kind": "stock", "at": f"{day} 09:00 KST", "ask": "", "picks": [], "stocks": {code: {"dossier": {"stance": stance, "conclusion": f"{code} 결론"}}}}


def run(ai, kr=None, us=None):
    kr, us = kr or market("K"), us or market("U")
    port, up = (strategy.portfolio_weights(L, 20, CFG, ai=ai) for L in (kr, us))
    strategy.merge_focus(port, kr, up, us, 80, CFG, set())
    w = {s["code"]: s["weight_pct"] for s in kr + us if s["weight_pct"]}
    assert sum(w.values()) + port["index_etf_pct"] == pytest.approx(80)
    return w, {e["code"]: e for p in (port, up) for e in p["log"]}, port, kr, us


def g4(*n):
    return {k: {"n": x, "why": ""} for k, x in zip(aipicks.PARTS, n)}


def load(f, today=TODAY, st=None):
    return aipicks.load(f, st or CFG["strategy"], today)


def test_report_becomes_points():
    def p(act, review=None, grades=None):
        return aipicks.points(act, review, grades, RULE)["score"]
    assert [p(a) for a in ("high", "mid", "buy", "low", "wait", "avoid")] == [90, 80, 70, 60, 35, 15]      # 확신이 낮은 추천은 '사도 됨'보다 낮다
    assert p("mid", grades=g4(3, 3, 3, 3)) == 80 and p("mid", grades=g4(5, 4, 2, 3)) == 86                 # 3점이 보통, 1점마다 3점
    assert p("mid", {"stance": "support", "reliability": 4}) == 90 and p("mid", {"stance": "oppose", "reliability": 2}) == 65
    assert p("high", {"stance": "support", "reliability": 5}, g4(5, 5, 5, 5)) == 100 and p("avoid", {"stance": "oppose", "reliability": 1}, g4(1, 1, 1, 1)) == 0


def test_opinions_block_but_do_not_reserve_seats(tmp_path):
    f = write(tmp_path / "r", picks("2027-01-10", [pick("K11", conviction="high"), pick("K0", "wait"), pick("K2")], dropped=why("U0"), passed=why("K1"),
                                    stocks=dossiers("K11", "K0", "K2", "U0"), previous=[{"code": "U1", "verdict": "drop", "why": "U1 이유"}, {"code": "U2", "verdict": "keep", "why": ""}]),
              study("2027-01-09", "U1", "buy"))
    w, log, port, kr, us = run(load(f))
    assert sorted(w) == ["K1", "K2", "K3", "K4", "U2", "U3", "U4", "U5"] or len(w) == 8 and "K11" not in w   # 추천이어도 점수가 모자라면 자리가 없다
    assert w["K1"] > w["K2"] > w["K3"]                                        # 점수가 높을수록 비중이 크다. 조사하지 않고 넘긴 종목(K1)은 막지 않는다
    for c, text in (("K0", "기다리기로 함 — 실적을 보고"), ("U0", "조사하고 뺌 — U0 이유")):
        assert log[c]["status"] == "out" and text in log[c]["why"]


def test_dropped_again_without_a_new_study(tmp_path):
    """지난 추천을 새로 뽑을 때 뺐으면, 다시 조사하지 못했어도 옛 추천 점수를 쓰지 않는다"""
    f = write(tmp_path / "r", picks("2027-01-05", [pick("U1")], stocks=dossiers("U1")), picks("2027-01-10", [], previous=[{"code": "U1", "verdict": "drop", "why": "U1 이유"}]))
    ai = load(f)
    assert ai["scores"]["U1"]["act"] == "wait" and "지난 추천에서 뺌 — U1 이유" in ai["out"]["U1"]["why"]


def test_ai_opinion_is_written_into_the_score_table(tmp_path):
    """담은 종목이 '관망'으로, 빼기로 한 종목이 '매수 후보'로 보이지 않게 등급 자리에 AI 의 의견을 적는다"""
    ai = load(write(tmp_path / "r", picks("2027-01-10", [pick("K11"), pick("K3"), pick("K1", "wait")], dropped=why("U0"), stocks=dossiers("K11", "K3", "K1", "U0")), study("2027-01-11", "K4", "buy")))
    kr, us = market("K"), market("U")
    kr[11]["score"].update(grade="white", why="55점이 안 됨")
    for s in kr + us:
        s["pick"]["ai"] = ai["scores"].get(s["code"])
    w, _, _, kr, us = run(ai, kr, us)
    seen = {p["code"]: (p["weight"], p["off"]) for p in aipicks.settle(ai, kr + us)["picks"]}
    aipicks.mark(ai, kr + us)
    by = {s["code"]: s["score"] for s in kr + us}
    assert {c: by[c].get("grade_label") for c in ("K11", "K3", "K4", "K1", "U0", "K2")} == {"K11": None, "K3": "AI 추천", "K4": "AI 사도 됨", "K1": "AI 기다리기", "U0": "AI가 뺌", "K2": None}
    assert by["K1"]["grade"] == by["U0"]["grade"] == by["K11"]["grade"] == "white" and by["U0"]["total"] == 80      # 점수는 바꾸지 않는다
    assert seen["K3"] == (w["K3"], None) and seen["K11"] == (0, "55점이 안 됨") and seen["K1"] == (0, None)
    assert next(s for s in kr if s["code"] == "K3")["bucket"] == aipicks.SEAT
    aipicks.mark(None, kr)


def test_wait_gets_half_when_the_rule_says_so(tmp_path):
    """2027-01-02 사용자 결정: '기다리기'는 점수가 되면 절반만 담는다. 추천에서 뺀 종목과 '피하기'는 그대로 담지 않는다"""
    f = write(tmp_path / "r", picks("2027-01-10", [pick("K11")], dropped=why("U0"), stocks=dossiers("K11", "U0")), study("2027-01-11", "K0", "wait"), study("2027-01-11", "U1", "avoid"))
    st = copy.deepcopy(CFG["strategy"])
    st["ai_picks"]["wait_share"] = 0.5
    ai = load(f, st=st)
    assert {c: x["share"] for c, x in ai["out"].items()} == {"K0": 0.5, "U0": 0, "U1": 0}
    kr, us = market("K"), market("U")
    us[3]["pick"]["score"] = 80                                               # K0 와 점수가 같은 종목
    w, log, _, kr, us = run(ai, kr, us)
    assert w["K0"] == pytest.approx(w["U3"] / 2, abs=0.11) and not {"U0", "U1"} & set(w) and log["K0"]["status"] == "in"
    aipicks.mark(ai, kr + us)
    by = {s["code"]: s["score"] for s in kr + us}
    assert (by["K0"]["grade"], by["K0"]["grade_label"]) == ("yellow", "AI 기다리기") and by["U0"]["grade"] == by["U1"]["grade"] == "white"


def test_later_opinion_wins(tmp_path):
    f = write(tmp_path / "r", study("2027-01-05", "K11", "avoid"), study("2027-01-05", "K1", "avoid"), picks("2027-01-10", [pick("K11"), pick("U11"), pick("K0", "wait")], stocks=dossiers("K11", "U11", "K0")),
              study("2027-01-12", "U11", "buy"), study("2027-01-15", "U11", "wait"), study("2027-01-15", "K0", "buy"))
    ai = load(f)
    assert {c: x["act"] for c, x in ai["scores"].items()} == {"K11": "mid", "K1": "avoid", "U11": "wait", "K0": "buy"} and sorted(ai["out"]) == ["K1", "U11"]
    w, log, *_ = run(ai)
    assert "K0" in w and "K1" not in w and "피하기로 함 — K1 결론" in log["K1"]["why"]


def test_grades_come_with_the_review_or_from_the_later_file(tmp_path):
    a, b = study("2027-01-10", "K0", "buy"), study("2027-01-11", "K1", "buy")
    b["stocks"]["K1"]["review"] = {"stance": "support", "reliability": 3, "grades": g4(5, 3, 3, 3)}
    f = write(tmp_path / "r", a, b)
    assert load(f)["scores"]["K0"]["score"] == 70
    (f / "grades.json").write_text(json.dumps({"stocks": {a["id"]: {"K0": g4(3, 4, 1, 3)}, b["id"]: {"K1": g4(1, 1, 1, 1)}}}), encoding="utf-8")
    s = load(f)["scores"]
    assert s["K0"]["score"] == 67 and s["K0"]["add"]["parts"] == -3 and s["K1"]["score"] == 81
    (f / "grades.json").write_text(json.dumps({"stocks": {}, "again": {b["id"]: {"K1": g4(3, 3, 3, 3)}}}), encoding="utf-8")       # 다시 채점한 것이 먼저다
    assert load(f)["scores"]["K1"]["score"] == 75


def test_when_reports_are_not_used(tmp_path):
    ed = picks("2027-01-10", [pick("K11")], dropped=why("K0"), stocks=dossiers("K11", "K0"))
    assert load(tmp_path / "없는폴더") is None and aipicks.settle(None, []) is None
    assert load(write(tmp_path / "theme", {**ed, "ask": "배당주"})) is None
    off = copy.deepcopy(CFG["strategy"])
    off["ai_picks"]["enabled"] = False
    f = write(tmp_path / "r", ed, {**picks("2027-01-11", [pick("K9")], stocks=dossiers("K9")), "ask": "배당주"})
    assert load(f, st=off) is None and sorted(load(f)["scores"]) == ["K0", "K11"]
    old = load(f, datetime(2027, 4, 20))
    assert old["old"] and old["picks"] == [] and not old["scores"] and run(old)[0] == run(None)[0]


def test_saved_reports_all_have_grades():
    """실제로 올라간 조사: 지금 쓰는 의견마다 네 항목 점수가 있다"""
    f = M.ROOT / "site" / "data" / "research"
    last = datetime.strptime(json.loads((f / "index.json").read_text(encoding="utf-8"))["editions"][0]["at"][:10], "%Y-%m-%d")
    ai = aipicks.load(f, yaml.safe_load((M.ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))["strategy"], last)
    assert ai["scores"] and all(len(x["grades"]) == 4 and 0 <= x["score"] <= 100 for x in ai["scores"].values())


def test_pipeline_mixes_the_report_into_the_score(tmp_path, monkeypatch):
    """회차 파일 → latest.json·portfolio.json 까지. 점수 = 기본점수와 AI 점수의 평균이고, 화면에 쓸 값이 함께 나간다"""
    monkeypatch.undo()
    install(monkeypatch, club=False)
    day = M.now_kst().strftime("%Y-%m-%d")
    write(tmp_path / "research", picks(day, [pick("005930", conviction="high"), pick("ZZZZ")], stocks=dossiers("005930", "ZZZZ")))
    assert M.main(["--out", str(tmp_path), "--limit", "12"]) == 0
    L, P = (json.loads((tmp_path / f).read_text(encoding="utf-8")) for f in ("latest.json", "portfolio.json"))
    for s in L["stocks"]:
        k = s["pick"]
        assert k["score"] == s["score"]["total"] and k["score"] == pytest.approx((k["base"] + (k["ai"]["score"] if "ai" in k else 50)) / 2, abs=0.11)
    s = next(s for s in L["stocks"] if s["code"] == "005930")
    assert s["pick"]["ai"]["score"] == yaml.safe_load((M.ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))["strategy"]["ai_picks"]["base"]["high"] and s["pick"]["ai"]["id"] == day and sum("ai" in x["pick"] for x in L["stocks"]) == 1
    assert (s["weight_pct"] > 0) == (s["bucket"] == aipicks.SEAT) and (s["score"]["grade_label"] == "AI 추천") == (s["pick"]["score"] >= 55)
    ai = L["meta"]["portfolio"]["ai"]
    assert P["ai"] == ai and ai["id"] == day and [(p["code"], p["weight"]) for p in ai["picks"]] == [("005930", s["weight_pct"]), ("ZZZZ", 0)] and "out" not in ai and "scores" not in ai
    assert sum(a["pct"] for a in P["allocation"]) == pytest.approx(100, abs=0.3)
