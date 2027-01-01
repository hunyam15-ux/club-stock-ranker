"""AI 추천이 기본형에 들어가는 규칙. 설정과 회차는 여기서 만든 것을 쓴다(실제 추천이나 설정이 바뀌어도 시험은 그대로여야 한다)"""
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
CFG["strategy"]["ai_picks"] = {"enabled": True, "seats": {"high": 1.5, "mid": 1, "low": 0.5}, "max_age_days": 90}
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


def study(day, code, stance):
    return {"id": f"{day}-{code}", "kind": "stock", "at": f"{day} 09:00 KST", "ask": "", "picks": [], "stocks": {code: {"dossier": {"stance": stance, "conclusion": f"{code} 결론"}}}}


def run(ai, kr=None, us=None):
    kr, us = kr or market("K"), us or market("U")
    port, up = (strategy.portfolio_weights(L, 20, CFG, ai=ai) for L in (kr, us))
    strategy.merge_focus(port, kr, up, us, 80, CFG, set())
    w = {s["code"]: s["weight_pct"] for s in kr + us if s["weight_pct"]}
    assert sum(w.values()) + port["index_etf_pct"] == pytest.approx(80)
    return w, {e["code"]: e for p in (port, up) for e in p["log"]}, port, kr, us


def test_picks_come_first_and_scores_fill_the_rest(tmp_path):
    f = write(tmp_path / "r", picks("2027-01-10", [pick("K11", conviction="high"), pick("U11"), pick("U10", conviction="low"), pick("K0", "wait")],
                                    dropped=why("U0"), passed=why("K1"), previous=[{"code": "U1", "verdict": "drop", "why": "U1 이유"}, {"code": "U2", "verdict": "keep", "why": ""}]))
    kr, us = market("K"), market("U")
    kr[11]["score"]["grade"], us[11]["trend_break"] = "red", True            # 점수로는 못 들어오는 종목이어도 추천이면 담는다
    w, log, port, kr, us = run(aipicks.load(f, CFG["strategy"], 80, TODAY), kr, us)
    assert (w["K11"], w["U11"], w["U10"]) == (15, 10, 5)                       # 확신이 높을수록 자리가 크다
    assert sorted(w) == ["K1", "K11", "K2", "K3", "U10", "U11", "U2", "U3"]   # 나머지 다섯 자리는 점수 순서. 조사하지 않고 넘긴 종목(K1)은 막지 않는다
    assert w["K1"] > w["K2"] == w["U2"] > w["K3"]
    for c, text in (("K0", "기다리기로 함 — 실적을 보고"), ("U0", "조사하고 뺌 — U0 이유"), ("U1", "지난 추천에서 뺌 — U1 이유")):
        assert log[c]["status"] == "out" and text in log[c]["why"]
    assert log["K11"]["bucket"] == log["U11"]["bucket"] == aipicks.SEAT and "K11" in port["core"]
    al = strategy.asset_allocation(kr, port, 20, None, CFG)
    assert al[0]["pct"] == pytest.approx(sum(s["weight_pct"] for s in kr))


def test_ai_opinion_is_written_into_the_score_table(tmp_path):
    """AI 가 고른 종목도 점수표 안에 점수 그대로 있다. 담은 종목이 '비쌈'으로, 빼기로 한 종목이 '매수 후보'로 보이지 않게 등급 자리에 AI 의 의견을 적는다"""
    ai = aipicks.load(write(tmp_path / "r", picks("2027-01-10", [pick("K11"), pick("K1", "wait")], dropped=why("U0"))), CFG["strategy"], 80, TODAY)
    kr, us = market("K"), market("U")
    kr[11]["score"].update(grade="red", why="비싼 편(가치 20점) −20점", reason="비싼 편(가치 20점) −20점 / 성장 90점")
    _, _, _, kr, us = run(ai, kr, us)
    aipicks.mark(ai, kr + us)
    by = {s["code"]: s["score"] for s in kr + us}
    assert {c: (by[c]["grade"], by[c].get("grade_label")) for c in ("K11", "K1", "U0", "K2")} == {"K11": ("green", "AI 추천"), "K1": ("white", "AI 기다리기"), "U0": ("white", "AI가 뺌"), "K2": ("green", None)}
    assert by["K11"]["total"] == 69 and by["U0"]["total"] == 80                                     # 점수는 바꾸지 않는다
    assert by["K11"]["why"] == "AI가 조사해서 고름" and by["K11"]["reason"] == "AI가 조사해서 고름 / 비싼 편(가치 20점) −20점 / 성장 90점"
    aipicks.mark(None, kr)                                                                          # 추천이 없으면 아무것도 적지 않는다


def test_same_group_as_a_pick_is_left_out(tmp_path):
    kr = market("K")
    kr[0]["group"] = kr[11]["group"] = "한그룹"
    w, log, *_ = run(aipicks.load(write(tmp_path / "r", picks("2027-01-10", [pick("K11")])), CFG["strategy"], 80, TODAY), kr)
    assert "K11" in w and "K0" not in w and "한그룹" in log["K0"]["why"] and len(w) == 8


def test_pick_without_data_gives_its_seat_back(tmp_path):
    ai = aipicks.load(write(tmp_path / "r", picks("2027-01-10", [pick("U99"), pick("K11"), pick("K5", "wait")])), CFG["strategy"], 80, TODAY)
    w, _, _, kr, us = run(ai)
    assert len(w) == 8 and w["K11"] == 10 and "U99" not in w
    seen = {p["code"]: (p["weight"], p["off"]) for p in aipicks.settle(ai, kr + us)["picks"]}
    assert seen["K11"] == (10, None) and seen["U99"][0] == 0 and "받지 못해" in seen["U99"][1] and seen["K5"] == (0, None)


def test_company_below_the_floor_gets_in_only_as_a_pick(tmp_path):
    us = [*market("U"), rec("U50", 99, extra=True), rec("U51", 98, extra=True)]
    w, *_ = run(aipicks.load(write(tmp_path / "r", picks("2027-01-10", [pick("U51")])), CFG["strategy"], 80, TODAY), us=us)
    assert w["U51"] == 10 and "U50" not in w


def test_too_many_picks_are_scaled_down_and_leave_no_score_seat(tmp_path):
    L = [pick(f"{t}{i}", conviction="high") for t in "KU" for i in (3, 4, 5)]
    w, log, *_ = run(aipicks.load(write(tmp_path / "r", picks("2027-01-10", L)), CFG["strategy"], 80, TODAY))
    assert sorted(w) == ["K3", "K4", "K5", "U3", "U4", "U5"] and max(w.values()) - min(w.values()) < 0.2
    assert log["K0"]["why"] == "AI 추천으로 자리가 다 참"


def test_later_opinion_wins(tmp_path):
    f = write(tmp_path / "r", study("2027-01-05", "K11", "avoid"), study("2027-01-05", "K1", "avoid"), picks("2027-01-10", [pick("K11"), pick("U11"), pick("K0", "wait")]),
              study("2027-01-12", "U11", "buy"), study("2027-01-15", "U11", "wait"), study("2027-01-15", "K0", "buy"))
    ai = aipicks.load(f, CFG["strategy"], 80, TODAY)
    w, log, *_ = run(ai)
    assert w["K11"] == 10                                              # 추천보다 먼저 한 조사는 추천을 뒤집지 못한다
    assert "U11" not in w and "결론" in log["U11"]["why"] and ai["picks"][1]["off"] == log["U11"]["why"]    # 추천한 뒤의 조사가 기다리라고 하면 뺀다
    assert "K0" in w                                                   # 기다리던 종목을 나중 조사가 괜찮다고 하면 점수로 들어올 수 있다
    assert "K1" not in w and "피하기로 함 — K1 결론" in log["K1"]["why"]   # 추천에 없던 종목은 따로 한 조사를 따른다


def test_when_picks_are_not_used(tmp_path):
    base = run(None)[0]
    ed = picks("2027-01-10", [pick("K11")], dropped=why("K0"))
    assert aipicks.load(tmp_path / "없는폴더", CFG["strategy"], 80, TODAY) is None and aipicks.seats(None) == {} and aipicks.settle(None, []) is None
    assert aipicks.load(write(tmp_path / "theme", {**ed, "ask": "배당주"}), CFG["strategy"], 80, TODAY) is None
    off = copy.deepcopy(CFG["strategy"])
    off["ai_picks"]["enabled"] = False
    f = write(tmp_path / "r", ed, {**picks("2027-01-11", [pick("K9")]), "ask": "배당주"})
    assert aipicks.load(f, off, 80, TODAY) is None
    assert aipicks.seats(aipicks.load(f, CFG["strategy"], 80, TODAY)) == {"K11": 10}
    old = aipicks.load(f, CFG["strategy"], 80, datetime(2027, 4, 20))
    assert old["old"] and old["picks"] == [] and run(old)[0] == base and len(base) == 8


def test_pipeline_seats_the_pick(tmp_path, monkeypatch):
    """회차 파일 → latest.json·portfolio.json 까지. 등급이 나빠도 담기고, 화면에 쓸 값이 함께 나간다"""
    monkeypatch.undo()
    install(monkeypatch, club=False)
    day = M.now_kst().strftime("%Y-%m-%d")
    write(tmp_path / "research", picks(day, [pick("005930", conviction="high"), pick("ZZZZ")]))
    assert M.main(["--out", str(tmp_path), "--limit", "12"]) == 0
    L, P = (json.loads((tmp_path / f).read_text(encoding="utf-8")) for f in ("latest.json", "portfolio.json"))
    s = next(s for s in L["stocks"] if s["code"] == "005930")
    assert s["bucket"] == aipicks.SEAT and s["weight_pct"] > 0 and next(x for x in P["stocks"] if x["code"] == "005930")["weight_pct"] == s["weight_pct"]
    steps = json.loads((tmp_path / "stock" / "005930.json").read_text(encoding="utf-8"))["process"]
    assert (s["score"]["grade_label"], s["score"]["total"]) == ("AI 추천", s["pick"]["score"]) and steps[-1]["name"].startswith("점수 ")
    ai = L["meta"]["portfolio"]["ai"]
    assert P["ai"] == ai and ai["id"] == day and [(p["code"], p["weight"]) for p in ai["picks"]] == [("005930", s["weight_pct"]), ("ZZZZ", 0)] and "out" not in ai
    assert sum(a["pct"] for a in P["allocation"]) == pytest.approx(100, abs=0.3)
