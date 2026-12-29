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


def test_focus_weights():
    fo = {"temperature": 5, "min_pct": 2}
    w = strategy.focus_weights({"a": 95, "b": 70, "c": 69}, 80, fo)
    assert w == {"a": 80}                                  # 크게 앞서면 몰빵
    w = strategy.focus_weights({"a": 80, "b": 80, "c": 75}, 80, fo)
    assert abs(w["a"] - w["b"]) < 1e-9 and 2.6 < w["a"] / w["c"] < 2.8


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
