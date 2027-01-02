import json

from collector import main as M

from . import fake_sources


def boom(*a, **k):
    raise RuntimeError("403")


def install(monkeypatch, club: bool):
    """가짜 데이터 + 작은 목록 허용 + 모임 시트 켜기/끄기(설정 파일의 값과 상관없이 시험한다)"""
    monkeypatch.delenv("DART_API_KEY", raising=False)
    fake_sources.install(monkeypatch)
    real = M.load_yaml

    def cfg(p):
        d = real(p)
        if p.name == "settings.yaml":
            d["universe"]["min_listing"] = 10
            d["sheet"]["enabled"] = club
        return d
    monkeypatch.setattr(M, "load_yaml", cfg)


def test_pipeline_end_to_end(tmp_path, monkeypatch):
    install(monkeypatch, club=False)
    monkeypatch.setattr("collector.main.fetch_csv", boom)    # 시트를 껐으면 읽지도 않는다
    (tmp_path / "my_portfolio.json").write_text(json.dumps({"cash_krw": 1000000, "holdings": [
        {"code": "005930", "qty": 10, "avg_price": 50000}, {"name": "KODEX 200", "code": "069500", "qty": 5, "avg_price": 30000}]}),
        encoding="utf-8")
    assert M.main(["--out", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    st = data["stocks"]
    codes = {s["code"] for s in st}
    assert "069500" not in codes                             # ETF 제외
    assert data["meta"]["universe"]["excluded"].get("거래대금 미달", 0) > 0
    assert [s["rank"] for s in st] == list(range(1, len(st) + 1))
    for s in st:
        assert s["score"]["grade"] in ("green", "yellow", "white", "red")
        assert isinstance(s["thesis"]["ideas"], list) and s["thesis"]["checks"]
        assert (tmp_path / "stock" / f"{s['code']}.json").exists()
    assert data["meta"]["sheet"] is None and not any(s["club"] for s in st)
    assert not [p.name for p in tmp_path.rglob("*.json") if "모임" in p.read_text(encoding="utf-8")]    # 껐으면 메모·목표가 문구도 남지 않는다
    det = json.loads((tmp_path / "stock" / f"{st[0]['code']}.json").read_text(encoding="utf-8"))
    assert det["chart"] and det["summary"] and "pitches" not in det
    assert sum(s["weight_pct"] for s in st) <= 100
    assert any((tmp_path / "history").glob("*.json"))
    fo = json.loads((tmp_path / "follow.json").read_text(encoding="utf-8"))
    assert fo["nav"] == [{"d": "2027-01-01", "v": 100_000_000, "kospi": 0.0, "nasdaq": 0.0}] and not fo["targets"]    # 시험에서는 해외 자료를 못 받으므로 목록을 적지 않는다
    assert not json.loads((tmp_path / "follow_aggr.json").read_text(encoding="utf-8"))["targets"]
    ho = json.loads((tmp_path / "follow_hot.json").read_text(encoding="utf-8"))
    assert [x["code"] for x in ho["targets"][-1]["w"]] == data["meta"]["hot"]["buy"] and not ho["trades"]
    assert not (tmp_path / "day.json").exists()
    ag = data["meta"]["aggr"]
    assert set(ag["signal"]) == {"ndx", "kospi"} and isinstance(ag["signal"]["ndx"]["hold"], bool)
    h = data["meta"]["hot"]
    buy = [x for x in h["rows"] if x["act"] == "buy"]
    assert 0 < len(buy) <= 3 and sum(x["w"] for x in buy) + h["cash_pct"] == 100 and all(x["gap200"] >= 0 and x["why"] and x["stop"] < x["price"] for x in buy)
    for s in st:                # 비쌈·관망 종목은 포트폴리오에 없다
        assert not (s["weight_pct"] > 0 and s["score"]["grade"] in ("red", "white")), s["name"]
    my = data["meta"]["my"]
    assert my and len(my["holdings"]) == 2 and my["total"] > 1000000 and isinstance(my["flags"], list)


def test_club_sheet_can_be_turned_back_on(tmp_path, monkeypatch):
    install(monkeypatch, club=True)
    assert M.main(["--out", str(tmp_path), "--limit", "12"]) == 0
    st = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))["stocks"]
    assert {s["code"] for s in st if s["club"]} == {"073010", "005930", "0088M0"}    # 모임 종목은 조건에 안 맞아도 들어간다
    assert json.loads((tmp_path / "stock" / "005930.json").read_text(encoding="utf-8"))["pitches"]


def test_sheet_failure_stops_when_enabled(tmp_path, monkeypatch):
    install(monkeypatch, club=True)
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
