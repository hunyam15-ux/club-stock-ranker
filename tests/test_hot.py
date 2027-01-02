"""초고수익형(거래대금 50위 안에서 1년 가까이 가장 많이 오른 3종목) 규칙과 백테스트"""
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
    assert hot.Ranker(P2, V2).rank(t) == a                                # 뒤의 값이 바뀌어도 그날 순위는 그대로
    dv = (P * V)[:, t - hot.DVN + 1:t + 1].sum(axis=1)
    pool = np.argsort(-dv)[:50].tolist()
    assert {i for i, _ in a} == set(pool)                                 # 60일 거래대금 상위 50
    pos = {i: 0 for i in pool}                                            # 다섯 기간의 순위를 더한 값이 작은 순
    for b in hot.LOOKS:
        for k, i in enumerate(sorted(pool, key=lambda i: -(P[i, t - 20] / P[i, t - b]))):
            pos[i] += k
    q = [pos[i] for i, _ in a]
    assert q == sorted(q)
    assert all(up == (P[i, t] >= P[i, t - 199:t + 1].mean()) for i, up in a)
    assert hot.buys(a) == [i for i, up in a if up][:3]


def test_new_listing_needs_a_year():
    D, _, codes, P, V = world()
    P[0, :300] = np.nan
    V[0] *= 1000
    r = hot.Ranker(P, V)
    assert all(i != 0 for i, _ in r.rank(400)) and any(i == 0 for i, _ in r.rank(560))


def test_check_days_are_weekly():
    D = bdays("2026-11-02", 60)
    D.remove("2026-11-26")                                                # 추수감사절
    c = [D[i] for i in hot.check_days(D, 3)]                              # 목요일
    assert "2026-11-25" in c and "2026-11-19" in c and len(c) == len({datetime.fromisoformat(d).isocalendar()[:2] for d in D})
    assert D[hot.check_days(D, 0)[0]] == "2026-11-02"


def flat(T=360, n=3):
    P = np.ones((n, T)) * 10.0
    for i in range(n):
        P[i, 100:] = 20.0 - i                                             # 9~13개월 상승률 0위 > 1위 > 2위
    return P, np.ones((n, T)) * 1e6


def test_simulate_by_hand():
    P, V = flat()
    P[0, 305:] = 22.0                                                     # 산 뒤 +10%
    R = hot.Ranker(P, V)
    nav, _, trades, hold = hot.simulate(R, [300], 300, w=(1.0,), pool=3, vcap=None, cost=0.0015)
    assert list(hold) == [0] and hold[0][0] == 301 and not trades
    rf = (1 + hot.RF) ** (1 / 252) - 1
    bought = 1 + rf                                                       # 신호 다음 날 종가에 가진 돈 전부로 산다
    cash = -bought * 0.0015                                               # 비용은 현금에서 뺀다
    for _ in range(302, P.shape[1]):
        cash *= 1 + rf
    assert abs(nav[-1] - (bought * 1.1 + cash)) < 1e-9


def test_wild_stock_gets_less_money():
    P, V = flat(n=4)
    P[0, 50:301] *= np.where(np.arange(251) % 2, 1.0, 1.1)                # 날마다 ±10% → 연 150% 안팎
    R = hot.Ranker(P, V)
    v = R.vol(0, 300)
    assert v > 1.3
    got = R.weights([0, 1, 2], 300)
    assert abs(got[0] - 0.5 / v) < 1e-9 and got[1:] == [0.3, 0.2]
    nav, _, _, hold = hot.simulate(R, [300], 300, pool=4)
    assert abs(sum(h[2] for h in hold.values()) - (0.5 / v + 0.5)) < 0.02  # 남는 돈은 현금
    assert R.weights([0, 1, 2], 300, vcap=None) == [0.5, 0.3, 0.2]


def test_stop_sells_one_and_waits_for_the_next_check():
    P, V = flat(n=5)
    P[0, 306:] = 15.0                                                     # 20 → 15: 산 값보다 25% 아래
    R = hot.Ranker(P, V)
    nav, _, trades, hold = hot.simulate(R, [300, 320], 300, pool=5, vcap=None)
    assert trades[0][:3] == (301, 307, 0) and trades[0][4] and abs(trades[0][3] + 0.25) < 1e-9
    assert 0 not in hold and set(hold) == {1, 2, 3}                       # 빈자리는 다음 확인 날(320)에 채운다
    assert hold[3][0] == 321 and hold[1][0] == 301


def test_keeps_until_out_of_top_five():
    P, V = flat(n=8)
    P[0, 303:] = 19.99
    R = hot.Ranker(P, V)
    for j, want in ((4, True), (6, False)):                               # 한 달 뒤 순위에서 j위로 밀림
        Q = P.copy()
        Q[3:, 310:] = 60.0 - np.arange(5)[:, None]
        R = hot.Ranker(Q, V)
        rk = [i for i, _ in R.rank(330, 8)]
        k = rk.index(0)
        _, _, _, hold = hot.simulate(R, [300, 330], 300, pool=8, keep=k + (1 if want else 0), vcap=None)
        assert (0 in hold) == want


def test_empty_seats_stay_in_cash():
    P = np.ones((4, 360)) * 10.0
    P[:, 280:] = 5.0                                                      # 모두 200일 평균 아래 → 아무것도 담지 않는다
    nav, _, trades, hold = hot.simulate(hot.Ranker(P, np.ones((4, 360)) * 1e6), [300], 300)
    assert not hold and not trades and 1 < nav[-1] < 1.01


def test_one_stock_per_company():
    def x(code, eng, usd, name="가", type="stock"):
        return {"code": code, "eng": eng, "name": name, "type": type, "price": 10.0, "trade_usd": usd}
    L = [x("GOOG", "Alphabet Inc Class C", 9), x("GOOGL", "Alphabet Inc Class A", 8), x("BRK A", "Berkshire Hathaway Inc Class A", 1), x("BRK B", "Berkshire Hathaway Inc Class B", 5),
         x("QQQ", "Invesco QQQ", 99, type="etf"), x("AA", "", 3), x("BB", "", 2), x("PF", "Some Pref", 7, name="무슨 우선주")]
    assert [r["code"] for r in hot.busiest(L)] == ["GOOG", "BRK B", "AA", "BB"]
    assert [r["code"] for r in hot.busiest(L, ["GOOGL"])] == ["GOOGL", "BRK B", "AA", "BB"]      # 이미 쓰던 종목을 유지
    codes = hot.load_codes()
    assert "GOOGL" in codes and "GOOG" not in codes and "BRK B" in codes


def test_exchange_holidays():
    assert hot.holidays(2026) == ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"]
    h = hot.holidays(2027)
    assert h[0] == "2027-01-01" and "2027-03-26" in h and "2027-07-05" in h and "2027-12-24" in h
    assert "2027-12-31" not in h + hot.holidays(2028) and hot.holidays(2023)[0] == "2023-01-02"


def test_current_ignores_the_unfinished_session(monkeypatch):
    from . import fake_sources as F
    L = F.fake_hot_listing()
    data = F.fake_hot_prices([x["code"] for x in L], "")
    last = datetime.fromisoformat(data[0][-1])
    eve = datetime(last.year, last.month, last.day, 17, 0, tzinfo=hot.NY)
    a = hot.current(L, now=eve, data=data)
    assert a["last"] == data[0][-1] and len(a["buy"]) == 3 and a["cash_pct"] == 0 and [x["w"] for x in a["rows"] if x["act"] == "buy"] == [50, 30, 20]
    assert [x["rank"] for x in a["rows"]] == sorted(x["rank"] for x in a["rows"]) and len(a["next"]) == 2
    for x in a["rows"]:
        assert x["act"] == ("buy" if x["code"] in a["buy"] else "keep" if x["rank"] <= 5 else "sell") and (x["up"] or x["act"] != "buy")
    noon = hot.current(L, now=eve.replace(hour=12), data=data)                      # 장중에는 어제 종가로 고른 목록을 그대로 보여 준다
    assert noon["last"] == data[0][-2]
    P2 = data[3].copy()
    P2[:, -1] *= np.random.default_rng(0).uniform(0.5, 1.5, len(P2))
    assert hot.current(L, now=eve.replace(hour=12), data=(*data[:3], P2, data[4]))["buy"] == noon["buy"]

    def blocked(*a, **k):
        raise RuntimeError("429")
    monkeypatch.setattr(hot, "fetch", blocked)
    monkeypatch.setattr(hot, "fetch_naver", lambda info, codes, days: data)
    assert hot.current(L)["src"] == "네이버 증권"


def test_explain_says_why_and_what_to_watch():
    from . import fake_sources as F
    L = F.fake_hot_listing()
    h = hot.current(L, data=F.fake_hot_prices([x["code"] for x in L], ""))
    x, y = [r for r in h["rows"] if r["act"] == "buy"][:2]
    recs = {x["code"]: {"q_rev_g": 0.29, "q_g": 0.5, "fwd_rev_g": 0.2, "n_est": 20, "rev90": 0.12, "consensus": x["price"] / 1.5, "loss": True, "score": {"grade": "red"}},
            y["code"]: {"q_rev_g": -0.1, "fwd_rev_g": -0.05, "n_est": 9, "rev90": -0.2, "consensus": y["price"] * 1.3}}
    hot.explain(h, recs, {x["code"]: {"date": "2027-02-02", "est": True}})
    t = " ".join(x["why"])
    assert "+29%" in t and "애널리스트 20명" in t and "+12%" in t and x["earn"] == "2027-02-02" and x["grade"] == "red" and "+29%" in x["tag"] and x["dear"] == 33
    assert any("50% 비쌈" in c for c in x["care"]) and any("적자" in c for c in x["care"])
    assert any("+30%" in c for c in y["why"]) and any("-10%" in c for c in y["care"]) and any("줄어들" in c for c in y["care"])
    assert y["dear"] is None and all(r["why"] and r["tag"] and len(r["why"]) <= 5 and len(r["care"]) <= 4 for r in h["rows"])
    json.dumps(h, allow_nan=False)


def test_notes_expire():
    from datetime import date
    n = hot.load_notes(date(2027, 1, 1))
    assert set(n) >= {"MRNA"} and all(v["why"] and v["watch"] and v["src"][0]["url"].startswith("https://") for v in n.values())
    assert not hot.load_notes(date(2028, 1, 1))


def test_particle():
    assert [hot.ro(x) for x in ("크라우드 스트라이크 홀딩스", "모더나", "인텔", "마벨 테크놀로지 그룹", "AMD(어드밴스드)")] == ["크라우드 스트라이크 홀딩스로", "모더나로", "인텔로", "마벨 테크놀로지 그룹으로", "AMD(어드밴스드)로"]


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
    assert r["recent"]["from"] == "2017-05" and len(r["eras"]) == 3 and len(r["days"]) == 5
    assert r["recent"]["cagr"] == sorted(d["recent"] for d in r["days"])[2]          # 대표는 가운데 요일
    assert next(d for d in r["days"] if d["day"] == r["rule"]["day"])["all"] == r["all"]["cagr"]
    now = [x for x in r["table"] if x["now"]]
    assert {x["group"] for x in now} == {x["group"] for x in r["table"]} and len(now) == len({x["group"] for x in r["table"]})      # 묶음마다 지금 규칙이 한 줄
    assert all(x["mid"] == r["base"]["mid"] for x in now if x["group"] != "후보") and all(x["lo"] <= x["mid"] <= x["hi"] for x in r["table"])
    v = 1.0
    for x in r["years"].values():
        v *= 1 + x / 100
    assert abs(v / r["nav"][-1] - 1) < 0.02                                # 해마다 수익률을 곱하면 전체와 같다
    assert r["recent"]["after_tax"] <= r["recent"]["cagr"] and r["recent"]["range"][0] <= r["recent"]["cagr"] <= r["recent"]["range"][1]
    assert r["trades"]["gain"] > 0 > r["trades"]["loss"] and r["log"][-1]["out"] is None and r["log"][-1]["in"] <= r["to"]
    assert r["cases"]["all"]["n"] > 100 and r["cases"]["all"]["lo1"] < r["cases"]["all"]["med1"] < r["cases"]["all"]["hi1"]


def test_cases_match_a_direct_count():
    D, idx, codes, P, V = world(60, 700, 7)
    R = hot.Ranker(P, V)
    s = hot.situations(R, idx, D, 300)["all"]
    x = [P[i, t + 22] / P[i, t + 1] - 1 for t in range(300, 700 - 22) for i in hot.buys(R.rank(t))]
    assert s["med1"] == round(float(np.median(x)) * 100, 1) and s["win1"] == round(np.mean(np.array(x) > 0) * 100)


def test_ai_opinion_skips_or_halves():
    rk = [(i, i != 1) for i in range(14)]                                  # 1번은 200일 평균 아래
    assert hot.buys(rk) == [0, 2, 3] == hot.buys(rk, no={1, 5})            # 사는 종목이 안 걸리면 그대로
    assert hot.buys(rk, no={0, 3}) == [2, 4, 5]
    assert hot.buys(rk, no=set(range(9))) == [9]                           # 10위 밖까지 내려가지 않고 현금으로 둔다
    from . import fake_sources as F
    L = F.fake_hot_listing()
    data = F.fake_hot_prices([x["code"] for x in L], "")
    a = hot.current(L, data=data)
    c, why = a["buy"][0], {"label": "AI가 뺌", "why": "경쟁에서 밀림"}
    b = hot.current(L, data=data, ai_out={c: why, "없는종목": why})
    assert b["buy"] == [*a["buy"][1:], a["next"][0]] and c not in b["next"]
    row = {x["code"]: x for x in b["rows"]}
    assert row[c]["act"] == "skip" and row[c]["w"] == 0 and row[c]["ai"] == why and row[b["buy"][0]]["ai"] is None
    assert [row[x]["seat"] for x in b["buy"]] == [50, 30, 20] and b["cash_pct"] == 100 - sum(x["w"] for x in b["rows"])
    hot.explain(b, {})
    json.dumps(b, allow_nan=False)
    wait = {"label": "AI 기다리기", "why": "실적을 보고"}                     # 기다리기는 순서를 그대로 두고 절반만 산다
    d = hot.current(L, data=data, ai_out={c: wait})
    top = {x["code"]: x for x in d["rows"]}[c]
    assert d["buy"] == a["buy"] and top["act"] == "buy" and top["half"] and (top["seat"], top["w"]) == (50, 25) and d["cash_pct"] == a["cash_pct"] + 25
