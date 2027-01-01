import yaml

from collector import strategy, us
from collector.main import ROOT

CFG = yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))


def rec(code, sector, target, ni=(1, 2, 3), g=1.0):
    import random
    rnd = random.Random(code)
    px, d = 100.0, []
    for i in range(260):
        px *= 1 + rnd.gauss(0.0005 * g, 0.015)
        d.append([f"d{i:03d}", px, px, px, px, 1])
    return {"code": code, "name": code, "eng": code, "group": code.lower(), "sector": sector, "price": px, "mcap_usd": 1e11,
            "eps": 5.0, "bps": 20.0, "per": px / 5, "pbr": px / 20, "consensus": px * target, "_daily": d,
            "fin": {"매출액": [10, 11, 12], "EBIT": [2, 3, 4], "당기순이익": list(ni), "ROA": [5, 6, 7]},
            "q": {"EBIT": [1, 1, 1, 1, 1.5]}, "ok": True}


def test_select_and_scale():
    rs = [us.derive(rec(c, s, t, n), 0.1) for c, s, t, n in (
        ("A", "반도체", 1.5, (1, 2, 3)), ("B", "반도체", 1.5, (1, 2, 3)), ("C", "반도체", 1.5, (1, 2, 3)), ("D", "은행", 1.5, (1, 2, 3)),
        ("E", "제약", 1.05, (1, 2, 3)), ("F", "제약", 1.5, (1, -2, 3)), ("G", "제약", 1.5, (1, 2, 3)))]
    for r in rs:
        r["mcap_eok"] = 1e6
    us.add_growth_and_quality(rs)
    cfg = {**CFG, "strategy": {**CFG["strategy"], "selection": {**CFG["strategy"]["selection"], "min_score": 0}}}
    up = us.select(rs, 20, cfg, set())
    assert "F" in {e["code"] for e in up["log"]}          # 적자 기업도 후보
    kr = [{**us.derive(rec("K", "조선", 1.5), 0.1), "mcap_eok": 1e6, "code": "K"}]
    for r in kr:
        r["weight_pct"], r["bucket"], r["weight_why"] = 80.0, "코어", "점수 99 → 80.0%"
        r["pick"] = {"score": 99.0}
    port = {"log": [{"code": "K", "status": "in"}], "core": ["K"], "satellite": [], "sectors": [], "index_etf_pct": 0}
    strategy.merge_focus(port, kr, up, rs, 80, cfg, set())
    ws = {r["code"]: r["weight_pct"] for r in rs + kr if r["weight_pct"]}
    assert abs(sum(ws.values()) + port["index_etf_pct"] - 80) < 0.5 and max(ws, key=ws.get) == "K" and ws["K"] > 25
    assert us.brief(rs[0])["plan"]["stop"] < rs[0]["price"]


def val(code, value, below=True, quality=60, score=50.0, loss=False, group=None):
    return {"code": code, "name": code, "group": group or code, "sector": "x", "mcap_eok": 1e6, "trend_break": below, "loss": loss, "pick": {"score": score, "value": value, "quality": quality}}


def test_value_slots_ignore_the_200_day_line():
    sel = {"value_slots": {"n": 2, "min_value": 70, "exit_value": 50, "min_quality": 50}}
    pool = [val("cheap", 90), val("weak", 95, quality=30), val("lossy", 95, loss=True), val("mid", 75), val("up", 80, below=False), val("dear", 40), val("held", 55)]
    pick = lambda prev=set(), taken=(), groups=None: [s["code"] for s in strategy.value_picks(pool, list(taken), groups or {}, sel, prev)]  # noqa: E731
    assert pick() == ["cheap", "up"]                      # 싼 순서, 재무가 약하거나 적자면 제외. 200일선은 보지 않음
    assert pick({"held"}) == ["held", "cheap"]            # 담고 있던 종목은 가치 50점 아래로 비싸질 때까지 보유
    assert pick({"dear"}) == ["cheap", "up"]              # 50점 아래로 내려가면 판다
    assert pick(taken=[pool[0]]) == ["up", "mid"] and pick(groups={"cheap": 1}) == ["up", "mid"]


def test_portfolio_has_one_value_seat_per_market():
    import copy
    cfg = copy.deepcopy(CFG)
    cfg["strategy"]["selection"].update(min_score=0, minus=None, value_slots={"n": 2, "min_value": 70, "exit_value": 50, "min_quality": 50})

    def market(tag):
        out = []
        for i in range(30):      # 앞쪽 = 성장·추세 강함 / 뒤쪽 = 아주 싸지만 200일선 아래
            cheap = i >= 25
            out.append({"code": f"{tag}{i}", "name": f"{tag}{i}", "group": f"{tag}{i}", "sector": "x", "mcap_eok": 1e6, "ep": 0.3 if cheap else 0.02 + i / 1e4, "bp": 3.0 if cheap else 0.3 + i / 1e3,
                        "fcfy": 0.2 if cheap else 0.01, "growth": 100 - i, "mom": 1 - i / 30, "ret_3m": 30 - i, "vol_annual": 30, "trend_break": cheap, "fscore": {"score": 6, "known": 8},
                        "score": {"grade": "white", "total": 0, "quality_fails": []}})
        return out
    kr, us_ = market("K"), market("U")
    port = strategy.portfolio_weights(kr, 20, cfg)
    up = strategy.portfolio_weights(us_, 20, cfg)
    assert len(port["value"]) == 2 and all(int(c[1:]) >= 25 for c in port["value"]) and not any(int(c[1:]) >= 25 for c in port["core"] if c not in port["value"])
    strategy.merge_focus(port, kr, up, us_, 80, cfg, set())
    w = {s["code"]: (s["weight_pct"], s["bucket"]) for s in kr + us_ if s["weight_pct"]}
    vals = [c for c, (_, b) in w.items() if b == "가치주"]
    assert sorted(c[0] for c in vals) == ["K", "U"] and all(w[c][0] == 10.0 for c in vals)      # 시장마다 하나, 80% 의 1/8 씩
    assert len(w) <= 8 and abs(sum(x for x, _ in w.values()) + port["index_etf_pct"] - 80) < 0.6
    assert all(e["status"] == "out" and "가치주 자리" in e["why"] for e in port["log"] + up["log"] if e.get("bucket") == "가치주" and e["code"] not in vals)
    al = strategy.asset_allocation(kr, port, 20, None, cfg)
    assert abs(al[0]["pct"] - sum(s["weight_pct"] for s in kr)) < 0.2                             # 가치주 자리도 주식 몫에 들어간다


def test_growth_is_half_actual_half_forecast():
    rs = [{"code": str(i), "q_rev_g": i / 10, "qoq_rev": i / 20, "fwd_rev_g": (9 - i) / 10, "fwd_eps_g": (9 - i) / 5, "rev90": (9 - i) / 50, "expect": (9 - i) / 9} for i in range(10)]
    us.add_growth_and_quality(rs)
    assert all(abs(r["growth"] - 50) < 1e-6 for r in rs)          # 실적과 전망이 정반대면 가운데
    us.add_growth_and_quality(rs, forward=())
    assert rs[9]["growth"] == 95 and rs[0]["growth"] == 5          # 백테스트는 실적만
    for r in rs[:8]:
        r["fwd_rev_g"] = r["fwd_eps_g"] = r["rev90"] = r["expect"] = None
    us.add_growth_and_quality(rs)
    assert rs[9]["growth"] == 95                                   # 절반 넘게 비면 그날은 전망을 쓰지 않는다


def test_yahoo_tables():
    import pandas as pd

    from collector import yahoo_us as Y
    f = lambda d: pd.DataFrame(d).T  # noqa: E731
    rev = f({"0y": {"growth": 0.2, "avg": 100}, "+1y": {"growth": 0.3, "numberOfAnalysts": 12}})
    eps = f({"0y": {"avg": 2.0}, "+1y": {"avg": 3.0, "currency": "USD"}})
    d = Y.parse(rev, eps, f({"+1y": {"current": 3.0, "90daysAgo": 2.5}}))
    assert d["fwd_rev_g"] == 0.3 and abs(d["fwd_eps_g"] - 0.5) < 1e-9 and abs(d["rev90"] - 0.2) < 1e-9 and d["n"] == 12 and d["cur"] == "USD"
    assert Y.parse(rev, f({"0y": {"avg": -1.0}, "+1y": {"avg": 0.5}}), f({"+1y": {"90daysAgo": -0.2}}))["fwd_eps_g"] is None   # 적자에서는 증가율을 내지 않음
    t = pd.Timestamp
    i = pd.DataFrame({t("2025-12-31"): {"Total Revenue": 100, "Net Income": 10, "Operating Income": 15}, t("2024-12-31"): {"Total Revenue": 80, "Net Income": 8}})
    b = pd.DataFrame({t("2025-12-31"): {"Total Assets": 200, "Stockholders Equity": 120}, t("2024-12-31"): {"Total Assets": 180, "Stockholders Equity": 110}})
    c = pd.DataFrame({t("2025-12-31"): {"Operating Cash Flow": 14, "Capital Expenditure": -4}})
    rows = Y.rows_from(i, b, c)
    assert [r["year"] for r in rows] == [2024, 2025] and rows[-1]["capex"] == 4 and rows[0]["ocf"] is None


def test_focus_weights():
    fo = {"temperature": 5, "min_pct": 2}
    w = strategy.focus_weights({"a": 95, "b": 70, "c": 69}, 80, fo)
    assert w == {"a": 80}                                  # 크게 앞서면 몰빵
    w = strategy.focus_weights({"a": 80, "b": 80, "c": 75}, 80, fo)
    assert abs(w["a"] - w["b"]) < 1e-9 and 2.6 < w["a"] / w["c"] < 2.8


def test_round_sum():
    w = {"a": 17.46, "b": 14.88, "c": 9.97, "d": 6.29, "e": 5.36, "f": 6.04, "g": 10.0, "h": 10.0}
    r = strategy.round_sum(w)
    assert round(sum(r.values()), 6) == 80.0 and all(abs(r[c] - w[c]) < 0.1 for c in w)      # 그냥 반올림하면 80.1
    assert strategy.round_sum({}) == {} and strategy.round_sum({"a": 80.0}) == {"a": 80.0}


def test_universe_dedup():
    def x(code, name, eng, m):
        return {"type": "stock", "code": code, "name": name, "eng": eng, "price": 1, "mcap_usd": m * 1e9}
    L = [x("GOOGL", "알파벳 A", "Alphabet Inc Class A", 900), x("GOOG", "알파벳 C", "Alphabet Inc Class C", 890),
         x("SKHY", "SK하이닉스 ADR", "SK Hynix ADR", 800), x("S", "작은회사", "Small", 10), x("P", "페트로 우선주 ADR", "Petro Pref ADR", 90)]
    assert [u["code"] for u in us.pick_universe(L, 50)] == ["GOOGL"]


def test_listing_stops_at_the_floor(monkeypatch):
    """시총 순서로 받으므로, 기준보다 작은 회사가 나오면 그 거래소는 그만 받는다"""
    asked = []

    def page(path, params):
        asked.append((path.split("/")[3], params["page"]))
        return {"stocks": [{"symbolCode": f"{asked[-1][0]}{params['page']}", "marketValueRaw": str(40e9 - params["page"] * 10e9)}]}      # 300억, 200억, 100억, 0
    monkeypatch.setattr(us, "_js", page)
    assert len(us.fetch_listing(min_busd=15)) == 6 and asked == [(ex, p) for ex in ("NASDAQ", "NYSE") for p in (1, 2, 3)]
    asked.clear()
    assert len(us.fetch_listing(pages=2)) == 4


def test_small_companies_take_turns_for_estimates(tmp_path, monkeypatch):
    """큰 회사의 추정치는 날마다, 작은 회사는 받은 지 오래된 것부터 정한 수만큼 받는다"""
    import json
    from datetime import datetime

    import yfinance as yf

    from collector import yahoo_us as Y
    monkeypatch.setattr(Y, "STORE", tmp_path / "est.json")
    Y.STORE.write_text(json.dumps({"S1": {"n": 1, "at": "2026-12-31"}, "S2": {"n": 1, "at": "2026-12-20"}, "OLD": {"n": 1, "at": "2026-12-31"}}), encoding="utf-8")
    got = []

    class T:
        def __init__(self, code):
            got.append(code)
            self.revenue_estimate = self.earnings_estimate = self.eps_trend = None
    monkeypatch.setattr(yf, "Ticker", T)
    monkeypatch.setattr(Y, "parse", lambda *a: {"fwd_rev_g": 0.1, "fwd_eps": None})
    keep = Y.fetch_all(["B1", "B2"], datetime(2027, 1, 2), rest=["S1", "S2", "S3"], budget=2)
    assert sorted(got) == ["B1", "B2", "S2", "S3"]                                # 처음 보는 S3 와 더 오래된 S2
    assert {c: d["at"] for c, d in keep.items()} == {"B1": "2027-01-02", "B2": "2027-01-02", "S1": "2026-12-31", "S2": "2027-01-02", "S3": "2027-01-02"}      # 목록에서 사라진 OLD 는 지운다



def test_broad_sector():
    f = us.broad_sector
    assert {f("통합 오일 및 가스"), f("오일, 가스 정제 및 마케팅"), f("오일, 가스 탐사 및 생산"), f("오일 및 가스 수송 서비스")} == {"에너지"}
    assert {f("반도체"), f("컴퓨터 하드웨어"), f("반도체 장비 및 테스트"), f("전화 및 소형 장치")} == {"반도체·하드웨어"}
    assert f("은행") == f("손해보험") == f("투자 은행 및 중개 서비스") == "금융"
    assert f("전력 유틸리티") == "유틸리티" and f("상업용 REITs") == "부동산" and f("제약") == "헬스케어"
    assert f("항공우주 및 방위") == "산업재" and f("무알콜 음료") == "필수소비재" and f("기타 전문 소매") != "금융"


def test_fixed_cash():
    c = strategy.cash_policy(None, 0, {"cash": {**CFG["cash"], "fixed_pct": 20}})
    assert c["cash_pct"] == 20 and c["signal_pct"] == 40
    assert strategy.cash_policy(None, 0, {"cash": {**CFG["cash"], "fixed_pct": None}})["cash_pct"] == 40


def test_plan_and_notes_when_price_is_above_the_target():
    r = us.derive(rec("X", "반도체", 0.8), 0.1)                 # 목표가 = 주가의 72%
    p, t = us.plan(r, [0.3, 0.3, 0.4]), us.notes(r)
    assert p["tp1"] is None and p["tp2"] is None and p["stop"] < r["price"]
    assert any("39% 높음" in x for x in t["risks"])              # 1/0.72 − 1
