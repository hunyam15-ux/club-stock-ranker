"""키움 연동(trader): 가짜 증권사로 주문 계산·안전장치를 시험한다. 실제 키움에는 연결하지 않는다."""
import copy
from datetime import datetime

import pytest

from trader import app
from trader import plan as P
from trader.broker import Rejected, Unknown, num

NOW = datetime(2027, 1, 4, 9, 30, tzinfo=P.KST)
CFG = {**app.load_cfg(), "budget": 10_000_000, "max_buy_per_day": 10_000_000}
PF = {"generated_at": "2026-12-31 16:55 KST", "stocks": [
    {"code": "005930", "name": "삼성전자", "weight_pct": 30, "price": 70000}, {"code": "011200", "name": "HMM", "weight_pct": 20, "price": 20000},
    {"code": "028050", "name": "삼성E&A", "weight_pct": 10, "price": 50000}, {"code": "BAM", "name": "브룩필드", "market": "US", "weight_pct": 20, "price": 60}]}
NAMES = {"005930": "삼성전자", "011200": "HMM", "028050": "삼성E&A", "000660": "SK하이닉스", "035420": "NAVER", "069500": "KODEX 200"}


class Fake:
    """호가대로 바로 체결되는 증권사. fill 로 체결 비율, refuse·lost 로 사고를 흉내 낸다."""

    def __init__(self, cash=10_000_000, hold=None, px=None, fill=1.0, refuse=(), lost=(), day="20270104"):
        self.money, self.h = cash, dict(hold or {})
        self.px = {"005930": 70000, "011200": 20000, "028050": 50000, "000660": 200000, "035420": 200000, "069500": 60000, **(px or {})}
        self.fill, self.refuse, self.lost, self.day, self.sent, self.open, self.n = fill, set(refuse), set(lost), day, [], {}, 0

    def cash(self):
        return self.money

    def account(self):
        H = [P.Holding(c, NAMES[c], q, q, self.px[c], self.px[c]) for c, q in self.h.items() if q]
        return self.money + sum(x.qty * x.price for x in H), H

    def quotes(self, codes):
        return {c: P.Quote(c, NAMES[c], self.px[c], self.px[c] + P.tick(self.px[c]), self.px[c], self.day) for c in codes if c in self.px}

    def open_orders(self):
        return {n: {"code": o[1], "left": o[2]} for n, o in self.open.items() if o[2]}

    def order(self, side, code, qty, price):
        if code in self.refuse:
            raise Rejected("증거금 부족")
        self.sent.append((side, code, qty, price))
        self.n += 1
        done = int(qty * self.fill)
        self.h[code] = self.h.get(code, 0) + (done if side == "buy" else -done)
        self.money += (-1 if side == "buy" else 1) * done * price
        assert self.money >= 0 and self.h[code] >= 0
        if code in self.lost:
            raise Unknown("키움의 답을 받지 못했습니다.")
        self.open[f"{self.n:07d}"] = [side, code, qty - done]
        return f"{self.n:07d}"

    def cancel(self, no, code):
        self.open.pop(no)


@pytest.fixture
def book(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "stopped", lambda: False)
    return app.Book("demo", tmp_path)


def go(bk, book, cfg=CFG, pf=PF, now=NOW, **k):
    return app.once(bk, book, cfg, pf, now, sleep=lambda s: None, **k)


def test_first_run_builds_portfolio(book):
    bk = Fake()
    assert go(bk, book) == "ordered"
    assert bk.h == {"005930": 42, "011200": 99, "028050": 19} and book.s["own"] == bk.h       # 30%·20%·10%, 한 호가 위 지정가
    assert bk.money >= 4_000_000 and all(s == "buy" for s, *_ in bk.sent)                        # 현금 20% + 해외 몫 20%는 남긴다
    assert go(bk, book) == "later" and len(bk.sent) == 3                                       # 같은 달에는 다시 바꾸지 않는다
    assert go(bk, book, now=NOW.replace(month=2, day=1), pf={**PF, "generated_at": "2027-01-29 16:55 KST"}) == "off"   # 시세 날짜가 오늘이 아님 = 휴장


def test_rebalance_sells_dropped_and_leaves_my_own_stocks(book):
    bk = Fake(hold={"000660": 5, "035420": 3}, cash=8_000_000)
    book.s["own"] = {"000660": 4}                                                              # 4주는 프로그램이, 1주와 NAVER 는 내가 직접 산 것
    assert go(bk, book) == "ordered"
    assert bk.sent[0][:3] == ("sell", "000660", 4) and bk.h["000660"] == 1 and bk.h["035420"] == 3
    assert "000660" not in book.s["own"]


def test_band_ignores_small_gaps(book):
    book.s["own"] = {"005930": 41, "011200": 99, "028050": 19}
    bk = Fake(hold=dict(book.s["own"]), cash=4_200_000)
    assert go(bk, book) == "nothing" and not bk.sent


@pytest.mark.parametrize("pf, word", [({**PF, "generated_at": "2026-12-20 16:55 KST"}, "오래"), ({**PF, "generated_at": "N/A"}, "믿을 수"),
                                      ({**PF, "stocks": [{"code": "005930", "name": "삼성전자", "weight_pct": 130}]}, "100%")])
def test_bad_site_data_stops(book, pf, word):
    bk = Fake()
    with pytest.raises(P.Stop, match=word):
        go(bk, book, pf=pf)
    assert not bk.sent


def test_suspicious_price_or_name_is_skipped(book):
    bk = Fake(px={"011200": 4000})                                                             # 5분의 1 — 액면분할 의심
    pf = copy.deepcopy(PF)
    pf["stocks"][2]["name"] = "다른회사"
    go(bk, book, pf=pf)
    assert [c for _, c, *_ in bk.sent] == ["005930"]


def test_hours_weekend_and_stop_file(book, monkeypatch):
    bk = Fake()
    assert go(bk, book, now=NOW.replace(hour=8)) == "off" and go(bk, book, now=NOW.replace(hour=15, minute=20)) == "off"
    assert go(bk, book, now=NOW.replace(day=3)) == "off"                                       # 일요일
    monkeypatch.setattr(app, "stopped", lambda: True)
    assert go(bk, book) == "off" and not bk.sent


def test_never_spends_more_than_cash_or_daily_limit(book):
    bk = Fake(cash=1_000_000, hold={"035420": 45})                                             # 자산은 1천만 원이지만 현금은 100만 원
    go(bk, book)
    assert 0 <= bk.money < 1_000_000
    b2 = app.Book("demo", book.f.parent / "b")
    bk2 = Fake()
    go(bk2, b2, cfg={**CFG, "max_buy_per_day": 1_000_000})
    assert 10_000_000 - bk2.money <= 1_000_000


def test_loss_stop(book):
    book.s["peak"] = 13_000_000
    bk = Fake()
    assert go(bk, book) == "nothing" and not bk.sent


def test_unfilled_is_cancelled_and_retried(book):
    bk = Fake(fill=0.5)
    go(bk, book)
    assert not bk.open_orders() and [q for _, c, q, _ in bk.sent if c == "005930"] == [42, 21, 11]     # 남은 수량만 다시
    assert book.s["own"]["005930"] == bk.h["005930"] == 21 + 10 + 5


def test_two_refusals_stop_the_day(book):
    bk = Fake(refuse=("005930", "011200"))
    go(bk, book)
    assert not bk.sent and "last_month" not in book.s                                          # 다음 날 다시 해 본다


def test_lost_reply_is_not_resent(book):
    bk = Fake(lost=("005930",))
    go(bk, book)
    assert [c for _, c, *_ in bk.sent] == ["005930"] and book.s["own"] == {"005930": 42} and "last_month" not in book.s


def test_crash_in_the_middle_is_reconciled(book):
    book.s["pending"] = {"before": {"005930": 1}, "codes": ["005930"]}                         # 주문 뒤 PC가 꺼졌다
    bk = Fake(hold={"005930": 43}, cash=7_000_000)
    go(bk, book)
    assert book.s["own"]["005930"] == 42 and "pending" not in book.s and "005930" not in [c for _, c, *_ in bk.sent]


def test_real_money_needs_exact_words(book):
    real = {**CFG, "mode": "real"}
    for answer in ("", "y", "실전주문", "실전주문 9건"):
        bk = Fake()
        assert go(bk, book, cfg=real, ask=lambda q: answer) == "nothing" and not bk.sent
    bk = Fake()
    assert go(bk, book, cfg=real) == "nothing" and not bk.sent                                  # 물어볼 사람이 없으면 주문하지 않는다
    assert go(bk, book, cfg=real, ask=lambda q: "실전주문 3건") == "ordered" and len(bk.sent) == 3


def test_real_mode_has_no_auto(monkeypatch, capsys):
    monkeypatch.setattr(app, "load_cfg", lambda: {**CFG, "mode": "real"})
    assert app.main(["auto"]) == 1 and "자동 실행을 쓸 수 없습니다" in capsys.readouterr().out


def test_targets_and_numbers():
    kr, over, cash = P.read_targets(PF)
    assert [t.code for t in kr] == ["005930", "011200", "028050"] and len(over) == 1 and abs(cash - 0.4) < 1e-9
    kr, _, cash = P.read_targets(PF, "spread")
    assert abs(sum(t.weight for t in kr) - 0.8) < 1e-9 and abs(cash - 0.2) < 1e-9
    assert num("-0000070000") == 70000 and num("-12", True) == -12 and num("") == 0
    assert P.to_tick(70050, True) == 70100 and P.to_tick(19995, False) == 19990 and P.to_tick(501000, True) == 501000


def test_shared_settings_are_safe():
    c = app.load_cfg()
    assert c["mode"] == "demo" and c["site"].startswith("https://hunyam15-ux.github.io/")
