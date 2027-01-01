import datetime as dt
import json

import numpy as np
import yaml

from collector import backtest_us as B
from collector import strategy, us
from collector.main import ROOT


class OneToOne:
    def to_usd(self, cur, day):
        return 1.0


def fake_fin(got):
    rnd, out = np.random.default_rng(2), {}
    for u, _ in got:
        rows, q, rev = [], [], 1e8 * rnd.uniform(1, 9)
        for y in range(2013, 2026):
            rev *= 1 + rnd.normal(0.08, 0.15)
            ni = rev * rnd.normal(0.08, 0.08)
            rows.append({"year": y, "end": f"{y}-12-31", "filed": f"{y + 1}-02-15", "revenue": rev, "gross_profit": rev * .4, "op": ni * 1.3, "ni_parent": ni,
                         "ocf": ni * 1.2, "capex": rev * .03, "assets": rev * 2, "liabilities": rev, "equity_parent": rev, "equity": rev,
                         "current_assets": rev * .6, "current_liabilities": rev * .4, "noncurrent_liabilities": rev * .6, "inventories": rev * .1, "dps": 0, "eps": 1})
            for m, e, f in ((1, "03-31", "05-05"), (2, "06-30", "08-05"), (3, "09-30", "11-05")):
                q.append([f"{y}-{e}", f"{y}-{f}", rev * (.22 + .01 * m), ni / 4])
            q.append([f"{y}-12-31", f"{y + 1}-02-15", rev * .28, ni / 4])
        out[u["code"]] = {"cur": "USD", "rows": rows, "q": q}
    return out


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
        got.append(({"code": c, "name": c, "rcode": c, "price": p[-1], "mcap_usd": p[-1] * 1e9, "sector": "소프트웨어"}, [[x, y, y, y, float(y), 1] for x, y in zip(days, p)]))
    ix = 1000 * np.exp(np.cumsum(rnd.normal(0.0003, 0.01, T)))
    return got, [[x, y, y, y, float(y), 1] for x, y in zip(days, ix)]


def test_runs(tmp_path):
    cfg = yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))
    data = fake()
    res = B.run(cfg, tmp_path / "u.json", data, fake_fin(data[0]), OneToOne())
    assert res["version"] == cfg["strategy"]["selection"]["version"]
    assert set(res["variants"]) == {"now", "gate40", "weekly", "trend", "quarterly", "yearly", "hold", "pool", "g_accel", "g_yoy", *B.SHARED} and len(res["big"]) == 7
    assert res["coverage_pct"] > 95 and [g["id"] for g in res["study"]["groups"]][:2] == ["cheap_up", "cheap_down"]
    v = res["variants"]
    assert v["yearly"]["range"][0] <= v["yearly"]["stats"]["cagr"] <= v["yearly"]["range"][1]
    assert v["hold"]["turnover_ann"] < v["now"]["turnover_ann"] < v["weekly"]["turnover_ann"]
    assert json.loads((tmp_path / "u.json").read_text(encoding="utf-8"))["benchmark"]["nav"]


def test_no_lookahead():
    """t일 이후 주가·그 뒤에 접수된 공시를 바꿔도 t일 선택은 같아야 한다"""
    cfg = us.config_for(yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8")))
    got, spx = fake(120, 700)
    dates, codes, names, P, sh, _ = B.matrix(got, spx)
    ma, sec, fin = np.full_like(P, 1.0), {c: "소프트웨어·인터넷" for c in codes}, fake_fin(got)

    def pick(P_, fin_):
        have = B.Pool(P_, sh, codes, names, sec, fin_, OneToOne(), dates, ma, ma, 5e10).at(500)
        strategy.portfolio_weights(have, 0, cfg)
        return {x["code"]: x["weight_pct"] for x in have if x["weight_pct"]}
    a = pick(P, fin)
    Q, later = P.copy(), {}
    Q[:, 501:] *= 7
    for c, d in fin.items():
        later[c] = {"cur": "USD", "rows": [r if r["filed"] <= dates[500] else {**r, "revenue": 1, "ni_parent": -5} for r in d["rows"]],
                    "q": [x if x[1] <= dates[500] else [x[0], x[1], 1, -5] for x in d["q"]]}
    assert a == pick(Q, later) and abs(sum(a.values()) - 100) < 0.5
    later2 = {c: {**d, "rows": d["rows"][:1], "q": []} for c, d in fin.items()}
    assert a != pick(P, later2)          # 재무가 실제로 선택에 쓰인다


def test_size_moves_with_the_market(monkeypatch):
    """LARGE 위 회사를 지금의 500억 달러로 놓고 크기를 잰다. 그보다 작은 회사(small)는 줄이 아니라 자로만 재므로 큰 회사의 점수가 바뀌지 않는다"""
    monkeypatch.setattr(B, "LARGE", 20)
    got, spx = fake(40, 600)
    dates, codes, names, P, sh, _ = B.matrix(got, spx)
    ma = np.full_like(P, 1.0)
    pool = B.Pool(P, sh, codes, names, {c: "x" for c in codes}, fake_fin(got), OneToOne(), dates, ma, ma, 5e10)
    L = pool.at(500)
    assert [x["small"] for x in L] == [False] * 20 + [True] * 20 and L[19]["mcap_usd"] == 5e10 and L[0]["mcap_usd"] > 5e10 > L[20]["mcap_usd"]
    assert {x["code"]: x["growth"] for x in pool.at(500, 20)} == {x["code"]: x["growth"] for x in L[:20]}
    assert pool.other(("q_rev_g",)).at(500)[0]["code"] == L[0]["code"] and pool.at(500) == L


def test_simulate_accounting():
    P = np.array([[100.0, 100, 110, 121, 121]])
    nav, _, _ = B.simulate([0], lambda t, prev: {"X": 1.0}, P, ["X"], 0, 0.5, 0.0, 0.0)
    assert abs(nav[-1] - (0.5 + 0.5 * 1.21)) < 1e-9
