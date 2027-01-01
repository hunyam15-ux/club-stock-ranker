import json
from datetime import datetime, timedelta, timezone

import numpy as np

from collector import backtest_day as B
from collector import backtest_lev as LV
from collector import daytrade as D
from collector import live


KST = timezone(timedelta(hours=9))


def fake_panel(n=200, T=420, seed=0):
    r = np.random.default_rng(seed)
    C = 3000 * np.exp(np.cumsum(r.normal(0, 0.035, (n, T)), 1))
    O = np.concatenate([C[:, :1], C[:, :-1]], 1) * np.exp(r.normal(0, 0.008, (n, T)))
    H, L = np.maximum(O, C) * (1 + abs(r.normal(0, 0.01, (n, T)))), np.minimum(O, C) * (1 - abs(r.normal(0, 0.01, (n, T))))
    V = np.exp(r.normal(14, 1, (n, T))) * 8
    return [a.astype(np.float32) for a in (O, H, L, C, V)]


def test_signals_use_only_the_past():
    A = fake_panel()
    s = D.signals(*A)
    A2 = [a.copy() for a in A]
    for a in A2[:4]:
        a[:, 300:] *= 1.7
    A2[4][:, 300:] *= 9
    s2 = D.signals(*A2)
    assert s["breakout"].sum() > 20
    assert all((s[k][:, :300] == s2[k][:, :300]).all() for k in s)


def one(rows, t=0, **kw):
    a = np.array(rows, float).T[:, None, :]
    e, xd, xp, st = D.trades(np.array([0]), np.array([t]), *a, **kw)
    return float(e[0]), int(xd[0]), float(xp[0]), int(st[0])


def test_trade_rules():
    sig = [100, 100, 100, 100, 9]
    assert one([sig, [100, 104, 99, 103, 9], [103, 111, 102, 108, 9], sig]) == (100, 2, 110.00000000000001, 0)      # 익절
    e, d, x, st = one([sig, [100, 112, 94, 100, 9], sig, sig])
    assert (d, st) == (1, 0) and abs(x - 95) < 1e-9                              # 같은 날 둘 다 닿으면 손절
    assert one([sig, [100, 103, 98, 101, 9], [90, 99, 88, 97, 9], sig])[2] == 90   # 갭하락은 시가에 손절
    assert one([sig, [100, 103, 98, 101, 9], [101, 104, 97, 99, 9], [99, 103, 96, 102, 9]])[1:3] == (3, 102)      # 3일째 종가
    assert one([sig, [130, 130, 130, 130, 9], sig, sig])[3] == 1                 # 상한가 출발은 못 산다
    assert one([sig, [100, 103, 98, 101, 9]])[3] == 2                            # 아직 진행 중


def test_slot_sim_and_cost():
    years = ["2026"] * 6
    r = B.net_returns(np.array([100.0]), np.array([110.0]), np.array([3]), years)[0]
    side = D.COMMISSION + D.SLIPPAGE
    assert abs(r - (110 * (1 - side - 0.002) / (100 * (1 + side)) - 1)) < 1e-12
    A = fake_panel(150, 400, 2)
    dates = [f"{2015 + i // 246}-{i % 246 // 21 + 1:02d}-{i % 21 + 1:02d}" for i in range(400)]
    kq = np.linspace(100, 120, 400)
    import tempfile
    from pathlib import Path
    out = Path(tempfile.mkdtemp()) / "d.json"
    res = B.run(out, panel=(dates, [str(i) for i in range(150)], A, kq, kq), start="2015-03", cut="2015-12")
    assert set(res["setups"]) == {*D.SETUPS, "random"} and res["setups"]["breakout"]["all"]["n"] > 20
    assert json.loads(out.read_text(encoding="utf-8"))["rules"]["cost"] == 0.68      # 2016년 거래세 0.25%


def test_log_is_append_only(tmp_path):
    O, H, L, C, V = fake_panel(60, 60, 4)
    dates = [f"2026-{i // 21 + 1:02d}-{i % 21 + 1:02d}" for i in range(60)]
    codes = [str(i) for i in range(60)]
    p = tmp_path / "log.json"
    for T in (50, 50, 51, 52, 55):
        A = tuple(a[:, :T] for a in (O, H, L, C, V))
        f = D.features(*A)
        s = {k: np.zeros_like(v) for k, v in D.signals(*A, f).items()}
        s["breakout"][3, -1] = True
        lg = D.update_log(p, dates[:T], codes, A, s, f, {})
    d = [t["d"] for t in lg["trades"]]
    assert len(d) == 4 == len(set(d)) and lg["start"] == dates[49]                # 같은 날 두 번 돌려도 한 번만
    first = lg["trades"][0]
    assert first["st"] == 0 and abs(first["e"] - O[3, 50]) <= 1 and lg["sum"]["all"]["n"] >= 1


def test_intraday_and_theme_filter(monkeypatch):
    lst = [{"code": f"{i:05d}0", "name": f"n{i}", "end_type": "stock", "price": 2000.0, "change_pct": c, "trade_value_mil": tv, "volume": v}
           for i, (c, tv, v) in enumerate([(12, 30000, 900), (29.9, 50000, 900), (12, 30000, 100), (3, 90000, 900)], 1)]
    base = {"s": {x["code"]: [1900.0, 200] for x in lst}, "m": {"1": [x["code"] for x in lst], "2": [lst[0]["code"]]}}
    monkeypatch.setattr(D, "fetch_themes", lambda s: [{"no": 1, "name": "가", "chg": 5.0, "up": 3, "down": 0, "n": 4},
                                                      {"no": 2, "name": "너무 작음", "chg": 9.0, "up": 1, "down": 0, "n": 1}])
    r = D.intraday(None, lst, base)
    assert [x[0] for x in r["breakout"]] == ["000010"] and [x[0] for x in r["limitup"]] == ["000020"]
    assert [t["name"] for t in r["themes"]] == ["가"] and r["themes"][0]["top"][0][0] == "000020"


def test_next_wait():
    k = lambda h, m, d=30: datetime(2026, 12, d, h, m, tzinfo=KST)  # noqa: E731
    assert live.next_wait(k(8, 43)) == 18 * 60 and live.next_wait(k(10, 0), "OPEN") == 600
    assert live.next_wait(k(10, 0), "CLOSE") == 0 and live.next_wait(k(15, 30), "CLOSE") == 600        # 장 마감 직후 한 번 더
    assert live.next_wait(k(15, 41), "OPEN") == 0 and live.next_wait(k(10, 0, 26), "OPEN") == 0 and live.next_wait(k(20, 0)) == 0
    u = lambda *a: live.next_wait(datetime(*a, tzinfo=KST))  # noqa: E731
    assert u(2026, 12, 30, 23, 0) == 31 * 60 and u(2026, 12, 31, 0, 30) == 600 and u(2027, 1, 1, 5, 59) == 600      # 미국 장중에도 10분마다
    assert u(2027, 1, 1, 6, 10) == 600 and u(2027, 1, 1, 6, 16) == 0 and u(2027, 1, 1, 23, 40) == 0 and u(2027, 1, 2, 0, 30) == 0                    # 장이 끝난 뒤 · 새해 첫날 휴장
    assert u(2026, 7, 1, 22, 40) == 600 and u(2026, 7, 2, 5, 16) == 0 and u(2026, 7, 4, 2, 0) == 0                   # 서머타임 · 독립기념일 대체 휴장(7/3)


def test_stale_portfolio_is_noticed():
    st = lambda at, last, *t: live.stale({"generated_at": at + " KST", "hot": {"last": last} if last else None}, datetime(*t, tzinfo=KST))  # noqa: E731
    assert "미국 2026-12-31" in st("2027-01-01 03:04", "2026-12-30", 2027, 1, 1, 6, 20)                                  # 미국장이 끝났는데 어제 종가
    assert st("2027-01-01 03:04", "2026-12-30", 2027, 1, 1, 6, 10) == ""                                                 # 막 끝난 참이면 조금 기다린다
    assert st("2027-01-01 06:40", "2026-12-31", 2027, 1, 2, 9, 0) == "국내 2027-01-01 마감 반영 전"                          # 국내 예약이 빠진 날
    assert st("2027-01-01 16:50", "2026-12-31", 2027, 1, 4, 9, 0) == "" and st("2027-01-01 16:50", None, 2027, 1, 4, 9, 0) == ""   # 휴장일·주말은 부르지 않음


def test_leverage_math_and_rule():
    p = np.array([100, 110, 99.0])
    assert abs(LV.simulate(p, np.zeros(3), 2, np.ones(3, bool), fee=0)[-1] - (1.2 - LV.SPREAD / 252) * (0.8 - LV.SPREAD / 252)) < 1e-9
    r = np.random.default_rng(3)
    q = 100 * np.exp(np.cumsum(r.normal(0.0004, 0.013, 900)))
    import datetime as dt
    days, d = [], dt.date(2020, 1, 6)
    while len(days) < 900:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += dt.timedelta(1)
    m, w = LV.hold_mask(q, days, "D"), q >= LV.sma(q, 200)
    assert all(m[t] == w[t - 2] for t in range(203, 900))          # 신호 다음 날 종가에 바꾸므로 이틀 뒤 수익부터
    c = LV.current(list(zip(days, q)))
    j = days.index(c["checked"])
    assert c["hold"] == bool(w[j]) and days[j][:7] != days[j + 1][:7]
