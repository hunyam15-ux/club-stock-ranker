import datetime as dt
import json

import numpy as np
import yaml

from collector import backtest_us as B
from collector.main import ROOT


def fake(n=130, T=2700):
    rnd = np.random.default_rng(1)
    d, days = dt.date(2016, 1, 4), []
    while len(days) < T:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += dt.timedelta(days=1)
    got = []
    for k in range(n):
        p = 50 * np.exp(np.cumsum(rnd.normal(0.0003, 0.02, T)))
        c = B.BIG[k] if k < len(B.BIG) else f"T{k}"
        got.append(({"code": c, "name": c, "rcode": c, "price": p[-1], "mcap_usd": p[-1] * 1e9}, [[x, y, y, y, float(y), 1] for x, y in zip(days, p)]))
    ix = 1000 * np.exp(np.cumsum(rnd.normal(0.0003, 0.01, T)))
    return got, [[x, y, y, y, float(y), 1] for x, y in zip(days, ix)]


def test_runs(tmp_path):
    cfg = yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))
    res = B.run(cfg, tmp_path / "u.json", fake())
    assert set(res["variants"]) == {"ours", "cycle", "weekly", "quarterly", "yearly", "hold", "pool"} and len(res["big"]) == 7
    v = res["variants"]
    assert v["yearly"]["range"][0] <= v["yearly"]["stats"]["cagr"] <= v["yearly"]["range"][1]
    assert v["hold"]["turnover_ann"] < v["ours"]["turnover_ann"] < v["weekly"]["turnover_ann"]
    assert json.loads((tmp_path / "u.json").read_text())["benchmark"]["nav"]


def test_no_lookahead():
    """t일 이후 값을 바꿔도 t일 선택은 같아야 한다"""
    got, spx = fake(120, 700)
    dates, codes, names, P, sh, _ = B.matrix(got, spx)
    ma = np.full_like(P, 1.0)
    fo = {"temperature": 5, "min_pct": 2}
    a = B.pick(500, P, sh, codes, ma, set(), True, fo, 5)
    Q = P.copy()
    Q[:, 501:] *= 7
    assert a == B.pick(500, Q, sh, codes, ma, set(), True, fo, 5) and abs(sum(a.values()) - 1) < 1e-6


def test_simulate_accounting():
    P = np.array([[100.0, 100, 110, 121, 121]])
    nav, _, _ = B.simulate([0], lambda t, prev: {"X": 1.0}, P, ["X"], 0, 0.5, 0.0, 0.0)
    assert abs(nav[-1] - (0.5 + 0.5 * 1.21)) < 1e-9
