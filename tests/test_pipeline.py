import json

from collector import main as M

from . import fake_sources


def test_pipeline_end_to_end(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    fake_sources.install(monkeypatch)
    monkeypatch.setitem(M.__dict__, "ROOT", M.ROOT)
    import yaml
    real = M.load_yaml

    def cfg(p):
        d = real(p)
        if p.name == "settings.yaml":
            d["universe"]["min_listing"] = 10
        return d
    monkeypatch.setattr(M, "load_yaml", cfg)
    (tmp_path / "my_portfolio.json").write_text(json.dumps({"cash_krw": 1000000, "holdings": [
        {"code": "005930", "qty": 10, "avg_price": 50000}, {"name": "KODEX 200", "code": "069500", "qty": 5, "avg_price": 30000}]}),
        encoding="utf-8")
    assert M.main(["--out", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    st = data["stocks"]
    codes = {s["code"] for s in st}
    assert {"073010", "005930", "0088M0"} <= codes          # 모임 종목은 항상 포함
    assert "069500" not in codes                             # ETF 제외
    assert data["meta"]["universe"]["excluded"].get("거래대금 미달", 0) > 0
    assert [s["rank"] for s in st] == list(range(1, len(st) + 1))
    for s in st:
        assert s["score"]["grade"] in ("green", "yellow", "white", "red")
        assert isinstance(s["thesis"]["ideas"], list) and s["thesis"]["checks"]
        assert (tmp_path / "stock" / f"{s['code']}.json").exists()
    club = [s for s in st if s["club"]]
    assert len(club) == 3
    det = json.loads((tmp_path / "stock" / "005930.json").read_text(encoding="utf-8"))
    assert det["pitches"] and det["chart"] and det["summary"]
    assert sum(s["weight_pct"] for s in st) <= 100
    assert any((tmp_path / "history").glob("*.json"))
    day = json.loads((tmp_path / "day.json").read_text(encoding="utf-8"))
    assert day["themes"] and all("신규상장" not in t["name"] for t in day["themes"]) and set(day["cands"]) == set(day["setups"])
    base = json.loads((tmp_path / "day_base.json").read_text(encoding="utf-8"))
    assert len(base["s"]) > 30 and base["m"] and (tmp_path / "day_log.json").exists()
    ag = data["meta"]["aggr"]
    assert set(ag["signal"]) == {"ndx", "kospi"} and isinstance(ag["signal"]["ndx"]["hold"], bool)
    h = data["meta"]["hot"]
    buy = [x for x in h["rows"] if x["act"] == "buy"]
    assert 0 < len(buy) <= 3 and sum(x["w"] for x in buy) + h["cash_pct"] == 100 and all(x["gap200"] >= 0 and x["why"] and x["stop"] < x["price"] for x in buy)
    for s in st:                # 비쌈·관망 종목은 포트폴리오에 없다
        assert not (s["weight_pct"] > 0 and s["score"]["grade"] in ("red", "white")), s["name"]
    my = data["meta"]["my"]
    assert my and len(my["holdings"]) == 2 and my["total"] > 1000000 and isinstance(my["flags"], list)
    _ = yaml


def test_sheet_failure_stops(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("403")
    monkeypatch.setattr("collector.main.fetch_csv", boom)
    assert M.main(["--out", str(tmp_path)]) == 2
    assert not (tmp_path / "latest.json").exists()


def test_quality_gate_config_path():
    """main 이 쓰는 관문 설정 위치(strategy.quality_gate)에 필요한 키가 모두 있는지."""
    from collector import strategy
    cfg = M.load_yaml(M.ROOT / "config" / "scoring.yaml")
    qc = cfg["strategy"]["quality_gate"]
    for k in ("min_fscore", "max_debt_ratio", "min_masters_ratio", "masters_min_known", "fin_call_budget"):
        assert k in qc
    s = {"masters": {"met": 5, "known": 12, "ratio": 0.4}, "fscore": {"score": 6, "known": 8},
         "_fin_rows": [{"year": 2025, "ni_parent": 1, "ocf": 2, "capex": 1, "liabilities": 1, "equity": 2}] * 3}
    assert strategy.quality_gate(s, qc) is None
