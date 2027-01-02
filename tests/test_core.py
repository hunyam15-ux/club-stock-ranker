from pathlib import Path

import yaml

from collector import consensus, market, scoring, strategy
from collector.sheet import club_target, parse_sheet, parse_target, parse_ticker
from collector.util import parse_korean_amount, round_tick, to_num

ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))
# 균형형 규칙(다섯 항목 균형, 재무·섹터 제한, 비중 상한)의 단위 테스트. config 의 숫자가 바뀌어도 시험은 그대로여야 한다
CFG["strategy"]["selection"].update(weights={"quality": 30, "value": 25, "growth": 15, "flow": 30}, flow={"trend": 20, "low_vol": 10}, ai=None, minus=None, value_slots=None, focus=None, require_quality=True)
CFG["strategy"]["max_weight_pct"] = 15
CFG["strategy"]["quality_gate"]["enabled"] = True
CFG["strategy"]["diversification"].update(max_per_sector=2, max_sector_pct=40)
CFG["strategy"]["core_satellite"].update(core_min_mcap_eok=100000, core_size=4, satellite_size=2)


# ------------------------------------------------------------- 시트
def test_parse_ticker():
    assert parse_ticker("KOSDAQ:073010") == ("073010", "KOSDAQ")
    assert parse_ticker("KRX:005930") == ("005930", "KOSPI")
    assert parse_ticker("042700") == ("042700", None)
    assert parse_ticker("0088M0") == ("0088M0", None)
    for f in ("NE", "IONQ", "IBIDF", "", None, "TLT"):
        assert parse_ticker(f) == (None, None)


def test_parse_target():
    assert parse_target("7,600") == 7600
    assert parse_target("N/A") is None
    assert parse_target("200,000~240,000") == 220000


def test_parse_sheet_fixture():
    text = (ROOT / "tests" / "fixtures" / "sample_sheet.csv").read_text(encoding="utf-8")
    stocks, stats = parse_sheet(text)
    codes = [s.code for s in stocks]
    assert codes == ["073010", "005930", "0088M0"]          # 해외·티커없음·두 번째 표 제외
    assert "042700" not in codes
    s1 = stocks[0]
    assert s1.pitches[0].presenter == "갑" and s1.pitches[0].price_at_pitch == 3805
    assert "줄3" in s1.idea and "CB" in s1.risk
    sam = stocks[1]
    assert len(sam.pitches) == 2 and sam.pitches[0].date == "2025-11-17"   # 최신순
    assert sam.name == "테스트반도체(재발표)"
    t, p = club_target(sam)
    assert t == 220000 and p.presenter == "을"
    assert sam.sheet_mcap == 11103938
    assert any("해외기업" in x for x in stats["foreign_or_no_ticker"])


# ------------------------------------------------------------- 유틸
def test_numbers():
    assert to_num("13.45배") == 13.45
    assert to_num("-1.2%") == -1.2
    assert to_num("N/A") is None
    assert parse_korean_amount("1,018조 4,523억") == 10184523
    assert parse_korean_amount("5,127억") == 5127


def test_ticks():
    assert round_tick(171_349) == 171_300
    assert round_tick(4_997, "down") == 4_995
    assert round_tick(512_345, "down") == 512_000


# ------------------------------------------------------------- 실적 파서
NAVER_ANNUAL = {"financeInfo": {
    "trTitleList": [{"isConsensus": "N", "title": "2024.12.", "key": "202412"},
                    {"isConsensus": "N", "title": "2025.12.", "key": "202512"},
                    {"isConsensus": "Y", "title": "2026.12.", "key": "202612"}],
    "rowList": [
        {"title": "매출액", "columns": {"202412": {"value": "1,000"}, "202512": {"value": "1,200"}, "202612": {"value": "1,500"}}},
        {"title": "당기순이익", "columns": {"202412": {"value": "90"}, "202512": {"value": "95"}, "202612": {"value": "130"}}},
        {"title": "지배주주순이익", "columns": {"202412": {"value": "80"}, "202512": {"value": "90"}, "202612": {"value": "-"}}},
        {"title": "ROE", "columns": {"202412": {"value": "9.0"}, "202512": {"value": "10.85"}, "202612": {"value": "12"}}},
        {"title": "부채비율", "columns": {"202412": {"value": "80.1"}, "202512": {"value": "29.94"}, "202612": {"value": "-"}}},
        {"title": "EPS", "columns": {"202412": {"value": "-50"}, "202512": {"value": "100"}, "202612": {"value": "150"}}},
    ]}}


def test_naver_annual():
    a = consensus.parse_naver_annual(NAVER_ANNUAL)
    assert set(a) == {"2024", "2025", "2026"} and a["2026"]["estimate"] and not a["2025"]["estimate"]
    assert a["2025"]["net_income"] == 90 and a["2026"]["net_income"] == 130   # 지배주주 없으면 당기순이익
    assert a["2025"]["debt_ratio"] == 29.94 and "debt_ratio" not in a["2026"]
    est = consensus.estimates_for(a, 2026)
    assert est["eps_g_cur"] == 50.0 and est["eps_g_next"] is None and est["next"] == {}
    est25 = consensus.estimates_for(a, 2025)
    assert est25["eps_g_cur"] is None and est25["turnaround_cur"]          # 적자→흑자


# ------------------------------------------------------------- 점수
BASE = dict(price=10000, target=14000, target_source="보수적 목표가", per=8, pbr=0.8, fwd_per=6, bench_per=12,
            bench_pbr=1.2, mos_pct=40, has_consensus=True, eps_growth=25, op_growth=30, turnaround=False, roe=14, op_income_last=500,
            surprise_pct=8, q_op_yoy=40, orders_pct=20, orders_count=2, revision_pct=3, range_pos=0.25,
            ret_1m=-5, ret_3m=-10, vol_annual=30, below_ma200=False, dilution_pct=0, debt_ratio=60, memo_text="")


def test_score_good_stock_is_green():
    r = scoring.score_stock(BASE, CFG)
    assert r["grade"] == "green", (r["total"], r["reason"])
    assert "보수적 목표가 대비 +40%" in r["reason"] or "안전마진" in r["reason"]
    assert r["coverage"] == 1.0 and not r["quality_fails"]


def test_negative_upside_is_red():
    r = scoring.score_stock({**BASE, "target": 9000}, CFG)
    assert r["grade"] == "red" and "현재가 ≥ 보수적 목표가" in r["flags"]


def test_quality_fail_is_penalty():
    r0 = scoring.score_stock(BASE, CFG)
    r = scoring.score_stock({**BASE, "roe": 2}, CFG)
    assert r["penalty_detail"]["quality"] == CFG["quality"]["penalty_per_fail"] and r["total"] < r0["total"]


def test_falling_knife_is_minus_3():
    s = {**BASE, "revision_pct": None}
    r0 = scoring.score_stock(s, CFG)
    r = scoring.score_stock({**s, "ret_3m": -40, "below_ma200": True}, CFG)
    assert r["falling_knife"] and r["penalty_detail"]["knife"] == 3
    assert r["grade"] == "green" or r["total"] < CFG["grades"]["green"]   # 상한 없이 점수로만


def test_missing_data_is_conservative():
    full = scoring.score_stock(BASE, CFG)["total"]
    s = {**BASE, "surprise_pct": None, "q_op_yoy": None, "orders_count": 0, "revision_pct": None}
    r = scoring.score_stock(s, CFG)
    assert r["components"]["alpha"]["missing"] and r["total"] < full


def test_risk_penalty():
    r0 = scoring.score_stock(BASE, CFG)
    r1 = scoring.score_stock({**BASE, "dilution_pct": 12, "debt_ratio": 350, "memo_text": "CB 오버행, 유상증자"}, CFG)
    assert r1["penalty"] == min(15 + 10 + 6, CFG["risk"]["max_total"]) + 10   # 퀄리티(부채·희석) 2개 × 5
    assert r1["total"] < r0["total"] and r1["quality_fails"]


def test_conservative_target():
    from collector import thesis
    r = {"price": 10000, "target_cons": 20000, "fwd_eps": 1000, "bench": {"per": 12}, "fwd_basis_short": "2026E"}
    r["intrinsic"], _ = thesis.intrinsic_value(r, CFG)
    assert r["intrinsic"] == 1000 * 0.8 * 12
    t, src = thesis.conservative_target(r, CFG)
    assert t == 18000 and src == "보수적 목표가"    # 증권사 목표가에서 10% 깎은 값
    assert thesis.conservative_target({**r, "is_holdco": True}, CFG)[0] == 18000 * 0.8                       # 지주사는 20% 더
    assert thesis.conservative_target({**r, "target_cons": None}, CFG) == (9600, "내재가치")                 # 증권사 목표가가 없으면 내재가치
    assert thesis.conservative_target(r, {**CFG, "target": {**CFG["target"], "mode": "conservative"}})[0] == 9600   # 예전 방식(둘 중 낮은 값)
    sens = thesis.sensitivity(r, CFG)
    assert sens["rows"][0]["values"][2] == 12000


# ------------------------------------------------------------- 전략
def test_entry_and_exit_plan():
    deriv = {"low_60d": 9480, "low_120d": 8000}
    p = strategy.entry_plan(10000, deriv, CFG)
    prices = [e["price"] for e in p["entries"]]
    assert prices[0] == 10000 and prices[1] < 10000 and prices[2] < prices[1]
    assert "지지선" in p["entries"][1]["basis"]          # 9,500 근처 60일 저점에 맞춤
    assert p["stop"] < prices[2]
    x = strategy.exit_plan(10000, 14000, CFG)
    assert x["tp1"] == 12000 and x["tp2"] == 14000


def test_weights_core_satellite_and_cash():
    import copy
    CFG = copy.deepcopy(globals()["CFG"])
    CFG["cash"]["fixed_pct"] = None
    CFG["strategy"]["quality_gate"]["enabled"] = False
    CFG["strategy"]["selection"]["mode"] = "grade"
    CFG["strategy"]["core_satellite"]["core_min_mcap_eok"] = 20000
    CFG["strategy"]["core_satellite"].update(core_size=4, satellite_size=2)
    CFG["strategy"]["max_weight_pct"] = 20
    def mk(code, mcap, grade="green", total=75, sector=None, name=None):
        return {"code": code, "name": name or code, "mcap_eok": mcap, "vol_annual": 30, "mos_pct": 20,
                "sector": sector or "업종" + code, "score": {"grade": grade, "total": total, "quality_fails": []}}
    stocks = [mk("a", 90000), mk("b", 50000), mk("c", 40000), mk("d", 30000), mk("e", 25000),
              mk("s1", 3000), mk("s2", 2000), mk("s3", 1500), mk("x", 50000, "red", 20)]
    port = strategy.portfolio_weights(stocks, 40, CFG)
    assert port["core"] == ["a", "b", "c", "d"] and port["satellite"] == ["s1", "s2"]   # 코어 4 · 새틀라이트 2
    w = {s["code"]: s["weight_pct"] for s in stocks}
    assert abs(w["a"] + w["b"] + w["c"] + w["d"] - 48) < 0.5 and w["x"] == 0      # 60 × 0.8
    assert all(w[k] <= 8 for k in ("s1", "s2"))
    alloc = strategy.asset_allocation(stocks, port, 40, {"kr10y": {"value": 3.0}}, CFG)
    assert abs(sum(a["pct"] for a in alloc) - 100) < 0.5
    # 진짜 개꿀 새틀라이트는 비중 확대
    stocks2 = [mk("a", 90000), mk("s1", 3000, "green", 88)]
    port2 = strategy.portfolio_weights(stocks2, 40, CFG)
    assert port2["satellite_boost"] and stocks2[1]["weight_pct"] > 8
    # 분산: 같은 그룹 1종목, 섹터 2종목까지
    st3 = [mk("h", 90000, total=90, sector="조선", name="HD현대"), mk("h2", 50000, total=89, sector="기계", name="HD건설기계"),
           mk("m1", 80000, total=88, sector="반도체"), mk("m2", 70000, total=87, sector="반도체"),
           mk("m3", 60000, total=86, sector="반도체"), mk("k", 40000, total=80, sector="은행")]
    for x in st3:
        x["group"] = __import__("collector.groups", fromlist=["group_of"]).group_of(x["name"])
    p3 = strategy.portfolio_weights(st3, 40, CFG)
    assert p3["core"] == ["h", "m1", "m2", "k"]
    why = {e["code"]: e for e in p3["log"]}
    assert "그룹" in why["h2"]["why"] and "섹터" in why["m3"]["why"]
    semi = sum(x["weight_pct"] for x in st3 if x["sector"] == "반도체")
    assert semi <= 60 * 0.4 + 0.2
    c = strategy.cash_policy({"last": 100, "ma_short": 90, "ma_long": 95, "ret_12m": -5}, 0, CFG, (10, ["하이일드 스프레드 5.00% ≥ 4.5% (+10%p)"]))
    assert c["cash_pct"] == 30 - 10 + 10 + 10 + 10


def test_quality_gate_masters_and_erc():
    import copy
    import numpy as np
    from collector import masters
    rows = [{"year": y, "revenue": 1e12 * (1 + 0.1 * i), "op": 1e11 * (1 + 0.1 * i), "ni_parent": 8e10 * (1 + 0.12 * i),
             "equity_parent": 5e11 * (1 + 0.08 * i), "equity": 5e11 * (1 + 0.08 * i), "assets": 1e12, "liabilities": 4e11,
             "current_assets": 4e11, "current_liabilities": 1.5e11, "noncurrent_liabilities": 1e11,
             "inventories": 1e11, "ocf": 1.2e11, "capex": 4e10, "gross_profit": 3e11 * (1 + 0.1 * i), "dps": 1000,
             "div_total": 2e10} for i, y in enumerate(range(2016, 2026))]
    good = {"code": "g", "_fin_rows": rows, "masters": masters.check(rows, 1.2e12, 5e4), "fscore": masters.fscore(rows)}
    qc = CFG["strategy"]["quality_gate"]
    assert strategy.quality_gate(good, qc) is None
    bad_rows = [dict(r, ni_parent=-1e10) if r["year"] == 2025 else r for r in rows]
    bad = {"code": "b", "_fin_rows": bad_rows, "masters": masters.check(bad_rows, 1.2e12, 5e4), "fscore": masters.fscore(bad_rows)}
    assert "순손실" in strategy.quality_gate(bad, qc)
    assert "수집 전" in strategy.quality_gate({"code": "n"}, qc)
    # 위험 균형: 변동성이 두 배인 종목은 같은 확신도면 비중이 대략 절반
    cov = np.array([[0.04, 0.0], [0.0, 0.16]])
    w = strategy.erc_weights(cov, [1, 1])
    assert abs(w[0] / w[1] - 2) < 0.05


def test_pool_selection():
    """후보군 방식: 크기와 목표가는 점수를 깎을 뿐 빼지 않고, 등급 정원과 무관하게 대형주로 코어를 채운다."""
    import copy
    C = copy.deepcopy(CFG)
    C["strategy"]["quality_gate"]["enabled"] = False
    C["strategy"]["selection"].update(min_score=0, minus={"size": {"big": 5000, "per": 10, "max": 20}, "target": {"need": 10, "per": 4, "max": 40}})
    C["strategy"]["core_satellite"]["core_min_mcap_eok"] = 20000
    C["strategy"]["core_satellite"].update(core_size=4, satellite_size=2)

    def mk(code, mcap, per, mom, up=40):
        return {"code": code, "name": code, "mcap_eok": mcap, "vol_annual": 30, "mos_pct": 20, "sector": "s" + code,
                "per": per, "pbr": 1.0, "mom": mom, "masters": {"ratio": 0.5}, "fscore": {"score": 6, "known": 8},
                "score": {"grade": "white", "total": 50, "quality_fails": [], "upside_pct": up}}
    st = [mk("small", 1500, 2, 0.9), mk("a", 90000, 8, 0.3), mk("b", 50000, 9, 0.2), mk("c", 40000, 10, 0.1),
          mk("d", 30000, 11, 0.0), mk("exp", 80000, 5, 0.5, up=2), mk("m", 8000, 7, 0.2)]
    port = strategy.portfolio_weights(st, 40, C)
    assert port["core"] == ["a", "b", "c", "d"] and port["satellite"] == ["m", "small"]      # 작은 회사도 점수가 높으면 들어온다
    by = {x["code"]: x["pick"] for x in st}
    assert by["small"]["minus"] == [{"k": "size", "pts": 17.4, "note": "시총 1,500억 원(5,000억 원 미만)"}] and "minus" not in by["a"]
    assert by["exp"]["minus"] == [{"k": "target", "pts": 32, "note": "목표가까지 2.0% 남음"}] and "이미 참" in next(e for e in port["log"] if e["code"] == "exp")["why"]
    assert st[1]["pick"]["trend"] > st[4]["pick"]["trend"]
    C["strategy"]["selection"]["min_score"] = 101
    assert not strategy.portfolio_weights(st, 40, C)["core"]


def test_base_year_does_not_jump_on_new_years_day():
    """2027-01-01: 2026년 실적이 아직 안 나왔는데 달력만 보고 2027년을 '올해'로 보면 추정치가 통째로 빈다"""
    from collector import consensus as C
    a = {"2024": {"eps": 100}, "2025": {"eps": 120}, "2026": {"eps": 180, "estimate": True}}
    assert C.base_year(a, 2026) == C.base_year(a, 2027) == 2026
    assert abs(C.estimates_for(a, C.base_year(a, 2027))["eps_g_cur"] - 50) < 1e-9
    b = {"2025": {"eps": 120}, "2026": {"eps": 170}, "2027": {"eps": 200, "estimate": True}}       # 실적이 나온 뒤
    assert C.base_year(b, 2027) == 2027
    assert C.base_year({"2025": {"eps": 1}}, 2026) == 2026 and C.base_year({}, 2027) == 2027
