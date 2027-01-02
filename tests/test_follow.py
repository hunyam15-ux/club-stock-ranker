"""1억 원으로 기본형을 따라 산 장부(collector/follow.py)"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from collector import follow as F

KST = ZoneInfo("Asia/Seoul")
k = lambda *a: datetime(*a, tzinfo=KST)  # noqa: E731
bar = lambda d, o, c: [d, o, max(o, c), min(o, c), c, 1]  # noqa: E731
W = lambda c, m, w: {"code": c, "m": m, "rcode": c, "name": c, "w": w}  # noqa: E731
KOSPI = [bar("2026-12-30", 90, 100), bar("2027-01-04", 110, 121), bar("2027-01-05", 121, 99)]
NASDAQ = [bar("2026-12-31", 90, 100), bar("2027-01-04", 200, 210)]
BARS = {"A": [bar("2026-12-30", 900, 1000), bar("2027-01-04", 1100, 1210), bar("2027-01-05", 1300, 1400)],
        "B": [bar("2027-01-04", 500, 500), bar("2027-01-05", 500, 500)], "U": [bar("2026-12-31", 10, 10), bar("2027-01-04", 20, 30)]}


def run(p, now, want, bars=BARS, at=None, kospi=KOSPI, nasdaq=NASDAQ):
    return F.update(p, now, at or now, want, lambda c, m, rc: bars[c], {"KOSPI": kospi, "NASDAQ": nasdaq}, 1000.0)


def test_buys_at_the_first_open_after_it_was_published(tmp_path):
    p = tmp_path / "follow.json"
    st = run(p, k(2027, 1, 2, 19, 0), [W("A", "KR", 50), W("U", "US", 30)])
    assert st["nav"] == [{"d": "2027-01-01", "v": F.CAPITAL, "kospi": 0.0, "nasdaq": 0.0}] and not st["pos"]      # 장이 열리기 전에는 현금뿐
    run(p, k(2027, 1, 3, 9, 0), [W("B", "KR", 50), W("U", "US", 30)])                  # 첫 장이 열리기 전에 바뀌었으면 마지막 목록을 산다
    st = run(p, k(2027, 1, 4, 16, 40), [W("A", "KR", 50), W("U", "US", 30)])           # 국내 장만 끝난 시각
    assert set(st["pos"]) == {"B"} and st["pos"]["B"]["qty"] == 100_000 and st["trades"][0]["price"] == 500      # 전날 종가가 아니라 시가
    assert st["nav"][-1]["kospi"] == 10.0 and st["nav"][-1]["nasdaq"] == 0.0           # 지수도 첫날 시가에서 잰다
    st = run(p, k(2027, 1, 5, 6, 30), [W("A", "KR", 50), W("U", "US", 30)])
    assert set(st["pos"]) == {"B", "U"} and [x["d"] for x in st["nav"]] == ["2027-01-01", "2027-01-04"] and st["nav"][-1]["nasdaq"] == 5.0
    st = run(p, k(2027, 1, 5, 16, 40), [W("A", "KR", 50), W("U", "US", 30)])           # B → A 로 바뀐 것은 다음 날 시가에
    assert set(st["pos"]) == {"A", "U"} and [(t["side"], t["code"]) for t in st["trades"]] == [("buy", "B"), ("buy", "U"), ("sell", "B"), ("buy", "A")]
    assert st["trades"][2]["pnl"] < 0 and st["cash"] >= 0                              # 값이 그대로여도 비용만큼 잃는다
    assert abs(F.value(st) - st["nav"][-1]["v"]) < 1


def test_running_again_changes_nothing(tmp_path):
    p, now, w = tmp_path / "follow.json", k(2027, 1, 5, 16, 40), [W("A", "KR", 50)]
    run(p, k(2027, 1, 2, 19, 0), w)
    a = run(p, now, w)
    assert run(p, now, w) == a and json.loads(p.read_text(encoding="utf-8")) == a
    b = run(p, now, [W("B", "KR", 50)], at=k(2027, 1, 5, 20, 0))                       # 받아 둔 자료로 다시 계산해도 지난 장에는 사지 않는다
    assert b["trades"] == a["trades"] and b["nav"] == a["nav"] and b["targets"][-1]["w"][0]["code"] == "B"


def test_small_drift_is_left_alone_and_splits_keep_the_value(tmp_path):
    p = tmp_path / "follow.json"
    run(p, k(2027, 1, 2, 19, 0), [W("A", "KR", 50)])
    st = run(p, k(2027, 1, 4, 16, 40), [W("A", "KR", 52)], kospi=KOSPI[:2])
    q, v = st["pos"]["A"]["qty"], st["pos"]["A"]["qty"] * 1210
    half = {"A": [[r[0], *(x / 2 for x in r[1:5]), 1] for r in BARS["A"]]}             # 2대 1 액면분할: 지난 가격까지 절반으로 다시 적힌다
    half["A"][2] = bar("2027-01-05", 605, 605)
    st = run(p, k(2027, 1, 5, 16, 40), [W("A", "KR", 52)], bars=half)
    assert st["pos"]["A"]["qty"] == 2 * q and round(st["pos"]["A"]["qty"] * st["pos"]["A"]["last"]) == v and len(st["trades"]) == 1


def test_waits_for_missing_prices_and_keeps_the_list_without_us_data(tmp_path):
    p = tmp_path / "follow.json"
    run(p, k(2027, 1, 2, 19, 0), [W("A", "KR", 50), W("U", "US", 30)])
    st = run(p, k(2027, 1, 4, 16, 40), None, bars={"A": BARS["A"]})
    assert st["done"]["KR"] == F.START and len(st["targets"]) == 1                     # 시세가 빠졌으면 미루고, 해외 자료가 없는 날의 목록은 쓰지 않는다
    st = run(p, k(2027, 1, 4, 18, 0), None)
    assert st["done"]["KR"] == "2027-01-04" and "A" in st["pos"]


def hot_now(last, buy, rows, nxt=()):
    """rows: {코드: (순위, 비중, 변동성, AI 의견)}"""
    return {"last": last, "buy": buy, "next": list(nxt), "holidays": ["2027-01-15"], "vcap": 100,
            "rows": [{"code": c, "rcode": c, "name": c, "rank": r, "w": w, "vol": v, "ai": {"label": ai} if ai else None} for c, (r, w, v, ai) in rows.items()]}


def book(pos, seen="2027-01-07", done=None, check="2027-01-04"):
    return {"trades": [1], "seen": seen, "check": check, "done": {"US": done}, "pos": {c: {"m": "US", "rcode": c, "name": c, "last": l, "px": p, "qty": 1} for c, (l, p) in pos.items()}}


def test_hot_book_follows_the_weekly_rule():
    rows = {"A": (1, 50, 80, None), "B": (4, 0, 80, None), "C": (7, 0, 80, None), "D": (2, 30, 200, "AI 기다리기"), "E": (3, 20, 50, None)}
    got = lambda st, last, buy=("A", "D", "E"), nxt=(): F.hot_want(hot_now(last, list(buy), rows, nxt))(st)  # noqa: E731
    w = lambda L: {x["code"]: x["w"] for x in L}  # noqa: E731
    st = F.new(999)
    assert w(got(st, "2026-12-31")) == {"A": 50, "D": 30, "E": 20} and st["check"] == "2026-12-31"      # 처음에는 지금 살 종목 그대로
    own = {"A": (10, 10), "B": (10, 10), "C": (10, 10)}
    assert got(book(own, done="2027-01-06", seen="2027-01-05"), "2027-01-06") is None                   # 수요일에는 순위가 밀려도 그대로
    st = book(own, done="2027-01-08")
    assert w(got(st, "2027-01-08")) == {"A": 50, "D": 8, "B": 20}                                       # 금요일: 7위 C 를 팔고 D 로. 변동성 200%라 절반, 기다리기라 또 절반
    assert got(st, "2027-01-08") is None                                                                # 같은 종가로 두 번 정하지 않는다
    assert got(book(own, done="2027-01-07", seen="2027-01-06"), "2027-01-08") is None                   # 장부가 아직 그 종가까지 오지 않았다
    assert w(got(book(own, done="2027-01-14", seen="2027-01-13", check="2027-01-08"), "2027-01-14")) == {"A": 50, "D": 8, "B": 20}      # 금요일이 쉬는 날이면 목요일에
    st = book({"A": (8, 10), "B": (9, 10)}, done="2027-01-06", seen="2027-01-05")
    assert w(got(st, "2027-01-06")) == {"B": None}                                                      # 손절: 그 종목만 팔고 나머지는 그대로
    assert got(book({"A": (8, 10)}, done="2027-01-06", seen="2027-01-05"), "2027-01-06") == []
    assert "A" not in w(got(book({"A": (8, 10), "B": (9, 10)}, done="2027-01-08"), "2027-01-08", nxt=("C",)))      # 손절한 날 바로 다시 사지 않는다


def test_stop_sells_only_that_stock(tmp_path):
    p = tmp_path / "follow_hot.json"
    run(p, k(2027, 1, 2, 19, 0), [W("A", "KR", 50), W("B", "KR", 30)])
    a = run(p, k(2027, 1, 4, 16, 40), [{**W("A", "KR", 0), "w": None}], kospi=KOSPI[:2])
    st = run(p, k(2027, 1, 5, 16, 40), None)
    assert set(st["pos"]) == {"A"} and st["pos"]["A"]["qty"] == a["pos"]["A"]["qty"] and st["pos"]["A"]["px"] == 1100 and st["trades"][-1]["side"] == "sell"
    st = run(p, k(2027, 1, 5, 17, 0), [])
    assert st["targets"][-1]["w"] == []                                                                 # 모두 손절하면 빈 목록(전부 현금)


def test_aggressive_book_splits_the_money():
    base, sig = [W("A", "KR", 60), W("U", "US", 20)], lambda on: {"weights": {"ndx2r": 0.7, "stocks": 0.3}, "signal": {"ndx": {"hold": on}}}  # noqa: E731
    assert [(x["code"], x["w"]) for x in F.aggr_want(base, sig(True))] == [("QLD", 70), ("A", 22.5), ("U", 7.5)]
    assert [x["code"] for x in F.aggr_want(base, sig(False))] == ["A", "U"] and F.aggr_want(None, sig(True)) is None and F.aggr_want(base, None) is None
