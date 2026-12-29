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
    p = us.select(rs, 40, cfg, set())
    why = {e["code"]: e for e in p["log"] if e["status"] == "out"}
    assert "순손실" in why["F"]["why"] and "목표가" in why["E"]["why"]
    assert sum(e["status"] == "in" and e["sector"] == "반도체·하드웨어" for e in p["log"]) == 1
    strategy.scale_portfolio(p, rs, 0.5)
    tot = sum(r["weight_pct"] for r in rs) + p["index_etf_pct"]
    assert abs(tot - 30) < 0.5
    assert us.brief(rs[0])["plan"]["stop"] < rs[0]["price"]


def test_universe_dedup():
    def x(code, name, eng, m):
        return {"type": "stock", "code": code, "name": name, "eng": eng, "price": 1, "mcap_usd": m * 1e9}
    L = [x("GOOGL", "알파벳 A", "Alphabet Inc Class A", 900), x("GOOG", "알파벳 C", "Alphabet Inc Class C", 890),
         x("SKHY", "SK하이닉스 ADR", "SK Hynix ADR", 800), x("S", "작은회사", "Small", 10), x("P", "페트로 우선주 ADR", "Petro Pref ADR", 90)]
    assert [u["code"] for u in us.pick_universe(L, 50)] == ["GOOGL"]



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
