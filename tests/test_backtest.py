import json

import yaml

from collector import backtest as B
from collector import fin_history

from . import fake_sources


def test_backtest_runs_on_fake_data(tmp_path, monkeypatch):
    """가짜 일봉·가짜 재무로 끝까지 돌고, 변형별 결과·통계가 나오는지."""
    monkeypatch.delenv("DART_API_KEY", raising=False)
    monkeypatch.delenv("KRX_API_KEY", raising=False)
    fake_sources.install(monkeypatch)
    monkeypatch.setattr("collector.macro.fetch_series", lambda *a, **k: [("2016-01-01", 4.0), ("2026-11-01", 3.0)])
    fin_dir = tmp_path / "fin"
    monkeypatch.setattr(B, "ROOT", tmp_path)
    (tmp_path / "data" / "fin").mkdir(parents=True)
    listing = fake_sources.fake_listing(None)
    for i, it in enumerate(listing):
        yrs = {}
        for k, y in enumerate(range(2015, 2026)):
            g = 1 + 0.05 * k * (1 + i % 3)
            yrs[str(y)] = {"revenue": 1e12 * g, "op": 1e11 * g, "ni_parent": 8e10 * g * (1 if i % 5 else -1),
                           "equity_parent": 5e11 * g, "equity": 5e11 * g, "assets": 1e12 * g, "liabilities": 4e11,
                           "current_assets": 4e11, "current_liabilities": 1.5e11, "noncurrent_liabilities": 1e11,
                           "ocf": 1.2e11 * g, "capex": 4e10, "gross_profit": 3e11 * g, "filed": f"{y + 1}0331"}
        (tmp_path / "data" / "fin" / f"{it['code']}.json").write_text(
            json.dumps({"v": fin_history.VERSION, "code": it["code"], "years": yrs, "asked": {}, "div_asked": {}}))
    root = B.Path(B.__file__).resolve().parents[1]
    cfg_sc = yaml.safe_load((root / "config" / "scoring.yaml").read_text(encoding="utf-8"))
    cfg_set = yaml.safe_load((root / "config" / "settings.yaml").read_text(encoding="utf-8"))
    cfg_set["universe"]["min_mcap_eok"] = 0
    out = tmp_path / "bt.json"
    res = B.run(cfg_sc, cfg_set, out, fin_budget=0, months_back=30)
    assert res["mode"] == "naver" and res["warnings"]
    v = res["variants"]["now"]
    assert v["months"] and len(v["nav"]) == len(v["months"]) and "cagr" in v["stats"]
    assert set(res["variants"]) == {v["id"] for v in cfg_sc["backtest"]["variants"]} >= {"now", "before", "yearly", "hold", "no_cash"}
    assert res["version"] == cfg_sc["strategy"]["selection"]["version"]                 # 화면이 지금 규칙으로 잰 성적인지 알아보는 표시
    assert res["benchmark"]["nav"] and json.loads(out.read_text(encoding="utf-8"))["variants"]
    _ = fin_dir
