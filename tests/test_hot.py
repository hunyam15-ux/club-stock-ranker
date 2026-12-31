"""초고위험형(거래대금 50위 안에서 12개월 상승률 1~3위) 규칙과 백테스트"""
import json
from datetime import datetime, timedelta, timezone

import numpy as np

from collector import hot

KST = timezone(timedelta(hours=9))


def bdays(a, n):
    out, d = [], datetime.fromisoformat(a)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


def world(n=70, T=600, seed=1, start="2020-01-01"):
    g = np.random.default_rng(seed)
    P = 40 * np.exp(np.cumsum(g.normal(0.0004, 0.02, (n, T)), axis=1))
    V = g.lognormal(14, 1.0, (n, T))
    return bdays(start, T), np.linspace(100, 130, T), [f"S{i}" for i in range(n)], P, V


def test_rank_uses_only_past_and_follows_the_rule():
    D, _, codes, P, V = world()
    t = 400
    a = hot.Ranker(P, V).rank(t)
    P2, V2 = P.copy(), V.copy()
    P2[:, t + 1:] *= 5
    V2[:, t + 1:] *= 9
    assert hot.Ranker(P2, V2).rank(t) == a                            # 뒤의 값이 바뀌어도 그날 순위는 그대로
    dv = (P * V)[:, t - hot.DVN + 1:t + 1].sum(axis=1)
    assert {i for i, _, _ in a} == set(np.argsort(-dv)[:50].tolist())     # 60일 거래대금 상위 50
    mom = [P[i, t - 20] / P[i, t - 251] - 1 for i, _, _ in a]
    assert mom == sorted(mom, reverse=True) and abs(mom[0] - a[0][1]) < 1e-12
    pick = hot.Ranker(P, V).pick(t)
    ok = [i for i, _, _ in a if P[i, t] >= P[i, t - 199:t + 1].mean()][:3]
    assert [i for i, _ in pick] == ok


def test_new_listing_needs_a_year():
    D, _, codes, P, V = world()
    P[0, :300] = np.nan
    V[0] *= 1000
    r = hot.Ranker(P, V)
    assert all(i != 0 for i, _, _ in r.rank(400)) and any(i == 0 for i, _, _ in r.rank(560))


def test_simulate_by_hand():
    T = 330
    P = np.ones((3, T)) * 10.0
    P[0, 200:] = 20.0                                                  # 12개월 동안 두 배 → 1등
    P[0, 305:] = 22.0                                                  # 산 뒤 +10%
    V = np.ones((3, T)) * 1e6
    R = hot.Ranker(P, V)
    nav, turn, holds = hot.simulate(R, [300], 300, k=1, pool=3, cost=0.0015)
    assert holds == {300: [0]}
    rf = (1 + hot.RF) ** (1 / 252) - 1
    bought = 1 + rf                                                    # 신호 다음 날 종가에 가진 돈 전부로 산다
    cash = -bought * 0.0015                                            # 비용은 현금에서 뺀다
    for t in range(302, T):
        cash *= 1 + rf
    assert abs(nav[-1] - (bought * 1.1 + cash)) < 1e-9


def test_empty_seats_stay_in_cash():
    T = 330
    P = np.ones((4, T)) * 10.0
    P[:, 280:] = 5.0                                                   # 모두 200일 평균 아래 → 아무것도 담지 않는다
    nav, _, holds = hot.simulate(hot.Ranker(P, np.ones((4, T)) * 1e6), [300], 300)
    assert holds == {300: []} and 1 < nav[-1] < 1.01


def test_one_stock_per_company():
    def x(code, eng, usd, name="가", type="stock"):
        return {"code": code, "eng": eng, "name": name, "type": type, "price": 10.0, "trade_usd": usd}
    L = [x("GOOG", "Alphabet Inc Class C", 9), x("GOOGL", "Alphabet Inc Class A", 8), x("BRK A", "Berkshire Hathaway Inc Class A", 1), x("BRK B", "Berkshire Hathaway Inc Class B", 5),
         x("QQQ", "Invesco QQQ", 99, type="etf"), x("AA", "", 3), x("BB", "", 2), x("PF", "Some Pref", 7, name="무슨 우선주")]
    assert [r["code"] for r in hot.busiest(L)] == ["GOOG", "BRK B", "AA", "BB"]
    assert [r["code"] for r in hot.busiest(L, ["GOOGL"])] == ["GOOGL", "BRK B", "AA", "BB"]      # 이미 쓰던 종목을 유지
    codes = hot.load_codes()
    assert "GOOGL" in codes and "GOOG" not in codes and "BRK B" in codes


def test_signal_day_around_month_turn():
    D = ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-30"]
    assert D[hot.signal_index(D, datetime(2026, 12, 31, 9, 0, tzinfo=KST))] == "2026-11-30"      # 뉴욕은 아직 12월 30일 저녁
    D.append("2026-12-31")
    assert D[hot.signal_index(D, datetime(2027, 1, 1, 9, 0, tzinfo=KST))] == "2026-11-30"        # 뉴욕 12월 31일 저녁: 아직 12월
    assert D[hot.signal_index(D, datetime(2027, 1, 1, 16, 40, tzinfo=KST))] == "2026-12-31"


def test_current_and_fallback(monkeypatch):
    from . import fake_sources as F
    L = F.fake_hot_listing()
    data = F.fake_hot_prices([x["code"] for x in L], "")
    r = hot.current(L, data=data)
    assert len(r["hold"]) == 3 and abs(sum(x["weight_pct"] for x in r["hold"]) + r["cash_pct"] - 100) < 0.2
    assert r["signal"][:7] < r["last"][:7] and r["trade"][:7] == r["last"][:7] and r["hold"][0]["mom_pct"] >= r["hold"][1]["mom_pct"]

    def blocked(*a, **k):
        raise RuntimeError("429")
    monkeypatch.setattr(hot, "fetch", blocked)
    monkeypatch.setattr(hot, "fetch_naver", lambda info, codes, days: data)
    assert hot.current(L)["src"] == "네이버 증권"


def test_fetch_stops_before_the_given_day(monkeypatch):
    D, idx, codes, P, V = world(3, 60)
    rows = {**{c: list(zip(D, P[i], V[i])) for i, c in enumerate(codes)}, "^GSPC": list(zip(D, idx, idx))}
    monkeypatch.setattr(hot, "_hist", lambda c, start: rows[c])
    d, i, c, p, v = hot.fetch(codes, "", before=D[-1])
    assert d == D[:-1] and p.shape == (3, 59) and abs(p[1, -1] - P[1, -2]) < 1e-12


def test_run_is_consistent():
    D, idx, codes, P, V = world(60, 7300, 5, "1998-01-02")
    r = hot.run(None, data=(D, idx, codes, P, V))
    json.dumps(r, allow_nan=False)
    assert r["recent"]["from"] == "2017-05" and len(r["eras"]) == 3 and len(r["grid"]) == 8 and all(len(g["cells"]) == 5 for g in r["grid"])
    base = next(g for g in r["grid"] if g["k"] == 3 and g["pool"] == 50)["cells"][0]
    assert abs(base["recent"] - r["recent"]["cagr"]) < 1e-9 and abs(base["all"] - r["all"]["cagr"]) < 1e-9
    v = 1.0
    for x in r["years"].values():
        v *= 1 + x / 100
    assert abs(v / r["nav"][-1] - 1) < 0.02                            # 해마다 수익률을 곱하면 전체와 같다
    assert len(r["holds"]) == 24 and all(len(x["c"]) <= 3 for x in r["holds"])
    nav = dict(zip(r["months"], r["nav"]))
    v = 1.0
    for x in r["holds"]:
        v *= 1 + x["r"] / 100
    first = r["holds"][0]["m"]
    before = r["months"][r["months"].index(first) - 1]
    assert abs(v / (r["nav"][-1] / nav[before]) - 1) < 0.12            # 달마다 수익을 곱하면 그동안의 순자산 변화와 비슷하다(교체일 하루 차이)
    assert r["recent"]["after_tax"] <= r["recent"]["cagr"] and r["recent"]["range"][0] <= r["recent"]["cagr"] <= r["recent"]["range"][1]
