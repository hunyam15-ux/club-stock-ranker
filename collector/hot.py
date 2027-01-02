"""초고수익형(2027-01-02 전 이름: 초고위험형): 거래가 가장 많은 미국 50종목 가운데 1년 가까이 가장 많이 오른 3종목. 아무 날에나 시작할 수 있다.

규칙(2027-01-01 개편, 사용자 요청 '지금 사야 할 종목을 알려 달라 · 살 수 있게 이유도 · 수익률도 더')
- 후보: 60일 거래대금 상위 50종목(한 회사 한 종목)
- 순위: 최근 한 달을 뺀 9·10·11·12·13개월 상승률로 각각 줄을 세워 그 순위를 평균(한 기간만 쓰면 결과가 운에 크게 흔들렸다)
- 사기: 순위대로 훑으며 200일 평균 위에 있는 3종목을 50·30·20. 250일 변동성이 연 100%를 넘는 종목은 넘는 만큼 덜 사고 남는 돈은 현금
- 매주 한 번 확인: 5위 밖으로 밀리고 '사는 3종목'에도 못 들면 팔고 다음 종목으로. 종목이 바뀔 때만 비중을 다시 맞춘다
- 손절: 산 값보다 20% 낮은 종가가 나오면 다음 거래일에 팔고, 빈자리는 다음 확인 날에 채운다
- AI 조사(2027-01-02, 사용자 요청): 조사해서 '기다리기'로 한 종목은 정해진 비중의 절반(HALF)만 사고 나머지는 현금, '피하기'나 '뺌'으로 한 종목은 새로 사지 않고 다음 순위로 채운다. 10위 안에 더 없으면 그 자리도 현금
  '기다리기'까지 빼면 거의 늘 현금 100%가 된다. 많이 오른 종목만 모은 순위라 값을 보는 조사에서는 대부분 기다리기가 나온다(2027-01-02 조사한 다섯 종목 모두)
  백테스트에는 이 줄이 없다(AI의 의견은 과거로 돌아가 시험할 수 없다). 화면에도 과거 성적은 순위대로만 샀을 때의 값이라고 적는다

어떻게 골랐나(docs/HANDOFF.md, SEARCH)
- 예전 규칙(12개월 상승률 1~3위, 매달)은 월말에 바꿨을 때만 연 44%였다. 바꾸는 날·후보 수·기간을 조금씩 바꾼 198가지의 가운데 값은 연 32%.
- 지금 규칙은 같은 방식으로 흔든 3,240가지의 가운데 값이 연 47.5%이고 87%가 40%를 넘었다. 1999~2017년도 조금 낫다(17% → 20%).
- 가장 높은 숫자를 낸 한 가지(12개월 상승률 ÷ 변동성, 47%)는 기간을 한 달만 바꿔도 25~32%로 내려가서 쓰지 않았다.

자료: 야후 파이낸스 일봉(yfinance, 분할이 가격·거래량에 반영됨). 지금도 상장된 회사뿐이라 망하거나 인수된 회사가 빠져 있다(생존편향).
신호는 그날 종가, 매매는 다음 거래일 종가, 비용은 매수·매도 각각 0.15%. 달러 기준, 배당·환율·세금 제외(세금을 뺀 값은 따로).
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from . import aipicks
from .util import log, now_kst

ROOT = Path(__file__).resolve().parents[1]
NY = ZoneInfo("America/New_York")
NOTES = ROOT / "config" / "hot_notes.yaml"        # 왜 올랐는지 기사로 찾아 적은 메모
CODES = ROOT / "data" / "hot_codes.json"          # 한 번이라도 거래대금 100위 안에 든 적 있는 종목(해마다 늘어난다)
POOL, KEEP, WEIGHTS, STOP = 50, 5, (0.5, 0.3, 0.2), 0.20
VCAP, VN = 1.0, 250                               # 250일 변동성이 연 100%를 넘는 종목은 넘는 만큼 덜 사고, 남는 돈은 현금
LOOKS, SKIP, LISTED = (189, 210, 231, 251, 273), 20, 251      # 9~13개월, 최근 한 달 제외, 1년은 상장돼 있어야 후보
MA, DVN = 200, 60
REACH, HALF = 10, 0.5                                        # AI 가 뺀 자리는 이 순위 안에서만 채운다. 더 내려가면 많이 오른 종목이라고 하기 어렵다
COST, RF, TAX = 0.0015, 0.025, 0.22
DAYS = ("월", "화", "수", "목", "금")
DROP = {"KDP"}                                    # 2018년 특별배당(주당 103.75달러) 때문에 가격만 보면 하루 -82%로 보인다
START, RECENT = "1998-01-01", "2017-05"
ERAS = (("1999~2009", "1999-07", "2009-12"), ("2010~2017년 봄", "2010-01", "2017-04"), ("2017년 봄~", RECENT, "2999-12"))


# ------------------------------------------------------------------ 자료
def _hist(code: str, start: str):
    """야후 일봉 [(날짜, 종가, 거래량)]. 못 받으면 None"""
    import time

    import yfinance as yf
    for k in range(3):
        try:
            h = yf.Ticker(code).history(start=start, auto_adjust=False, actions=False, timeout=20)
            if len(h) < 30:
                return None
            return list(zip(h.index.strftime("%Y-%m-%d"), h["Close"].astype(float), h["Volume"].astype(float)))
        except Exception as e:  # noqa: BLE001
            time.sleep(15 * (k + 1) if "Rate" in type(e).__name__ or "429" in str(e) else 2)
    return None


def fetch(codes: list[str], start: str, workers: int = 6, before: str = "9999") -> tuple[list[str], np.ndarray, list[str], np.ndarray, np.ndarray]:
    """(날짜, S&P500, 받은 종목, 종가[종목, 날], 거래량). 거래일은 S&P500 기준, 빈 날의 종가는 직전 값. before: 이 날짜 전까지만"""
    import logging
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    spx = _hist("^GSPC", start)
    if not spx:
        raise RuntimeError("야후에서 S&P500을 받지 못함")
    spx = [r for r in spx if r[0] < before]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        got = list(zip(codes, ex.map(lambda c: _hist(c.replace(".", "-").replace(" ", "-"), start), codes)))
    return matrix([r[0] for r in spx], np.array([r[1] for r in spx]), got)


def fetch_naver(info: dict[str, dict], codes: list[str], days: int) -> tuple:
    """야후가 막힌 날의 대안. 네이버 일봉은 주식 병합이 거래량에 반영되지 않아 후보 순위가 조금 다를 수 있다"""
    from . import us

    def one(c):
        try:
            return c, [(r[0], r[4], r[5] or 0) for r in us.fetch_daily(info[c]["rcode"], days)]
        except Exception:  # noqa: BLE001
            return c, None
    spx = us.fetch_daily(".INX", days, index=True)
    with ThreadPoolExecutor(max_workers=8) as ex:
        got = list(ex.map(one, codes))
    return matrix([r[0] for r in spx], np.array([r[4] for r in spx], float), got)


def matrix(dates: list[str], index: np.ndarray, got: list) -> tuple:
    ix = {d: i for i, d in enumerate(dates)}
    codes, P, V = [], [], []
    for c, rows in got:
        if not rows or c in DROP:
            continue
        p, v = np.full(len(dates), np.nan), np.zeros(len(dates))
        for d, x, q in rows:
            if d in ix and x == x and x > 0:
                p[ix[d]], v[ix[d]] = x, q if q == q else 0
        ok = np.where(~np.isnan(p))[0]
        if len(ok) < 30:
            continue
        for i in range(ok[0] + 1, len(p)):
            if np.isnan(p[i]):
                p[i] = p[i - 1]
        codes.append(c)
        P.append(p)
        V.append(v)
    return dates, index, codes, np.array(P), np.array(V)


# ------------------------------------------------------------------ 규칙
class Ranker:
    """t일 종가까지만 보고 후보와 순위를 매긴다"""

    def __init__(self, P: np.ndarray, V: np.ndarray):
        self.P, self.memo, self.vols = P, {}, {}
        self.dv = np.cumsum(np.nan_to_num(P * V), axis=1)

    def vol(self, i: int, t: int, n: int = VN) -> float:
        """t일까지 n일 동안의 연 변동성(1.0 = 100%)"""
        if (i, t, n) not in self.vols:
            p = self.P[i, max(0, t - n):t + 1]
            self.vols[i, t, n] = float(np.nanstd(p[1:] / p[:-1] - 1)) * 252 ** 0.5
        return self.vols[i, t, n]

    def weights(self, L: list[int], t: int, w: tuple = WEIGHTS, vcap: float | None = VCAP, vn: int = VN) -> list[float]:
        """순위대로 50·30·20, 다만 변동성이 vcap 을 넘는 종목은 그만큼 줄인다(합이 1보다 작으면 나머지는 현금)"""
        return [w[j] * (min(1.0, vcap / max(self.vol(i, t, vn), 0.01)) if vcap else 1.0) for j, i in enumerate(L)]

    def pool(self, t: int, n: int = POOL) -> np.ndarray:
        """60일 거래대금 상위 n종목(많은 순)"""
        ok = ~np.isnan(self.P[:, t - LISTED]) & ~np.isnan(self.P[:, t])
        x = np.where(ok, self.dv[:, t] - self.dv[:, t - DVN], -1.0)
        top = np.argsort(-x)[:n]
        return top[x[top] > 0]

    def rank(self, t: int, n: int = POOL, looks: tuple = LOOKS, skip: int = SKIP, drop: tuple | None = None) -> list[tuple[int, bool]]:
        """순위대로 [(종목번호, 200일 평균 위인가)]. drop 은 비교용: ("jump", 0.5) 1년 안에 하루 50% 넘게 뛴 종목 빼기, ("gap", 0.6) 200일 평균보다 60% 넘게 높은 종목 빼기"""
        k = (t, n, looks, skip, drop)
        if k not in self.memo:
            P, top = self.P, self.pool(t, n)
            q = np.zeros(len(top))
            for a in looks:
                g = np.nan_to_num(P[top, t - skip] / P[top, t - a] - 1, nan=-9.0)
                r = np.empty(len(top))
                r[np.argsort(-g)] = np.arange(len(top))
                q += r
            gap = P[top, t] / P[top, t - MA + 1:t + 1].mean(axis=1) - 1
            hit = np.zeros(len(top), bool)
            if drop:
                hit = gap >= drop[1] if drop[0] == "gap" else np.nanmax(P[top, t - VN + 1:t + 1] / P[top, t - VN:t], axis=1) - 1 >= drop[1]
            self.memo[k] = [(int(top[i]), bool(gap[i] >= 0)) for i in np.argsort(q, kind="stable") if not hit[i]]
        return self.memo[k]


def buys(rk: list[tuple[int, bool]], k: int = len(WEIGHTS), no=()) -> list[int]:
    """지금 새로 산다면: 순위대로 훑으며 200일 평균 위인 k종목. no: AI 가 조사하고 담지 않기로 한 종목. 하나라도 걸리면 나머지는 REACH 위 안에서만 채운다"""
    out = [i for i, up in rk if up][:k]
    return out if not set(out) & set(no) else [i for i, up in rk[:REACH] if up and i not in no][:k]


def check_days(dates: list[str], wd: int) -> list[int]:
    """매주 wd 요일(0=월)에 확인. 그날이 쉬는 날이면 그 앞 거래일, 앞에 거래일이 없으면 그 주 첫 거래일"""
    wk: dict = {}
    for i, d in enumerate(dates):
        x = date.fromisoformat(d)
        wk.setdefault(x.isocalendar()[:2], []).append((x.weekday(), i))
    return [([i for w, i in v if w <= wd] or [v[0][1]])[-1] for v in wk.values()]


def busiest(listing: list[dict], prefer=()) -> list[dict]:
    """개별 주식을 오늘 거래대금 순으로. 한 회사는 한 종목만(알파벳 A·C 처럼 여럿이면 prefer 에 있는 것, 없으면 가장 많이 거래된 것)"""
    from . import us
    keep, seen, out = set(prefer), set(), []
    rows = [x for x in listing if x["type"] == "stock" and x["price"] and not us.KOREAN.search(x["name"] or "") and "우선주" not in (x["name"] or "")]
    for x in sorted(rows, key=lambda x: (x["code"] not in keep, -(x.get("trade_usd") or 0))):
        k = us.company_key(x["eng"]) or x["code"]
        if k not in seen:
            seen.add(k)
            out.append(x)
    return sorted(out, key=lambda x: -(x.get("trade_usd") or 0))


# 규칙의 조건(상승률 기간·보유 순위·손절·후보 수·변동성 기준·확인 요일)을 조금씩 바꿔 돌린 분포. 한 번 계산한 값(2017-05~2026-12, 1999~2017) — docs/HANDOFF.md
SEARCH = {"at": "2027-01-01", "new": {"n": 3240, "mid": 47.5, "lo": 38.8, "hi": 57.9, "over40": 87, "mdd": -60.4, "old": 19.6},
          "before": {"n": 198, "mid": 31.9, "lo": 24.0, "hi": 42.8, "over40": 18, "mdd": -75.7, "old": 17.4}}


# ------------------------------------------------------------------ 백테스트
def simulate(R: Ranker, checks: list[int], t0: int, t1: int | None = None, *, pool: int = POOL, keep: int = KEEP, w: tuple = WEIGHTS,
             stop: float | None = STOP, looks: tuple = LOOKS, skip: int = SKIP, vcap: float | None = VCAP, vn: int = VN, drop: tuple | None = None, cost: float = COST) -> tuple:
    """매일 순자산(1에서 시작), 연 회전율, 끝난 거래 [(산 날, 판 날, 종목, 수익률, 손절인가)], 지금 보유 {종목: (산 날, 산 값, 몫)}. 빈자리는 현금(연 2.5%)"""
    P, T = R.P, t1 or R.P.shape[1]
    rf, chk = (1 + RF) ** (1 / 252) - 1, set(checks)
    nav, hold, cash, turn, trades, bought, order, stopped = [], {}, 1.0, 0.0, [], {}, None, set()

    def leave(i, t, stopped):
        a, p = bought.pop(i)
        trades.append((a, t, i, float(P[i, t] / p - 1), stopped))
    for t in range(t0, T):
        if t > t0:
            hold = {i: v * P[i, t] / P[i, t - 1] for i, v in hold.items()}
            cash *= 1 + rf
        tot = cash + sum(hold.values())
        if order:
            (kind, val), order = order, None
            if kind == "stop":                      # 손절한 종목만 팔고 나머지는 그대로
                tr = sum(hold[i] for i in val)
                for i in val:
                    cash += hold.pop(i)
                    leave(i, t, True)
            else:                                   # 종목이 바뀌었으니 순위대로 50·30·20(크게 흔들리는 종목은 덜)
                new = {i: tot * x for i, x in zip(val, R.weights(val, t - 1, w, vcap, vn))}
                tr = sum(abs(new.get(i, 0) - hold.get(i, 0)) for i in set(new) | set(hold))
                for i in [i for i in hold if i not in new]:
                    leave(i, t, i in stopped)
                for i in new:
                    bought.setdefault(i, (t, float(P[i, t])))
                hold, cash = new, tot - sum(new.values())
            cash -= tr * cost
            tot -= tr * cost
            turn += tr / tot / 2
        nav.append(tot)
        if t + 1 >= T:
            break
        stopped = {i for i in hold if stop and P[i, t] / bought[i][1] - 1 <= -stop}
        if t in chk:
            rk = R.rank(t, pool, looks, skip, drop)
            pos = {i: k for k, (i, _) in enumerate(rk)}
            tgt = [i for i in hold if pos.get(i, 999) < keep and i not in stopped]
            tgt += [i for i in buys(rk, 999) if i not in tgt and i not in stopped][:len(w) - len(tgt)]
            tgt.sort(key=pos.get)
            if set(tgt) != set(hold):
                order = ("set", tgt)
        elif stopped:
            order = ("stop", stopped)
    return np.array(nav), turn / ((T - t0) / 252), trades, {i: (*bought[i], v / tot) for i, v in hold.items()}


def summary(nav: np.ndarray, dates: list[str]) -> dict:
    y = (len(nav) - 1) / 252
    pk = np.maximum.accumulate(nav)
    dd = nav / pk - 1
    lo = int(np.argmin(dd))
    under = best = 0
    for v in dd:
        under = under + 1 if v < 0 else 0
        best = max(best, under)
    return {"cagr": round(float((nav[-1] / nav[0]) ** (1 / y) - 1) * 100, 1), "mdd": round(float(dd.min()) * 100, 1), "mdd_at": dates[lo][:7],
            "under_years": round(best / 252, 1)}


def years(nav: np.ndarray, dates: list[str]) -> dict[str, float]:
    out, prev = {}, nav[0]
    for i, d in enumerate(dates):
        if i + 1 == len(dates) or dates[i + 1][:4] != d[:4]:
            out[d[:4]] = round(float(nav[i] / prev - 1) * 100, 1)
            prev = nav[i]
    return out


def after_tax(yr: dict[str, float], n_years: float) -> float:
    """해마다 번 돈의 22%(해외주식 양도소득세)를 낸다고 볼 때의 연수익. 기본공제 250만 원과 손실 이월 없음은 무시"""
    v = 1.0
    for x in yr.values():
        v *= 1 + x / 100 * ((1 - TAX) if x > 0 else 1)
    return round((v ** (1 / n_years) - 1) * 100, 1)


def cut(nav: np.ndarray, D: list[str], a: str, b: str):
    ix = [i for i, d in enumerate(D) if a <= d[:7] <= b]
    lo = max(0, ix[0] - 1)
    return nav[lo:ix[-1] + 1] / nav[lo], D[lo:ix[-1] + 1]


# ------------------------------------------------------------------ 지금 살 종목
def current(listing: list[dict], now: datetime | None = None, data=None, ai_out: dict[str, dict] | None = None) -> dict:
    """마지막으로 끝난 장의 종가로 매긴 순위와 할 일(buy 새로 사기 · keep 갖고 있으면 보유 · sell 팔기 · skip AI 가 조사하고 담지 않기로 함). ai_out: aipicks.load 의 out. 장중에는 목록이 흔들리지 않게 어제 종가를 쓰고
    가격만 지금 값을 보여 준다. 매수 이유는 explain()이 재무 자료와 함께 붙인다. listing: us.fetch_listing 결과(오늘 거래대금이 큰 순으로 추린다)"""
    from . import us
    now = now or now_kst()
    ny = now.astimezone(NY)
    L = busiest(listing, load_codes())
    if sum(1 for x in L if x.get("trade_usd")) >= 100:
        L = L[:180]
    else:                                          # 거래량이 비어 있는 시간이면 시가총액 순으로 넉넉히
        L = sorted(L, key=lambda x: -(x["mcap_usd"] or 0))[:300]
    info = {x["code"]: x for x in L}
    src = "야후 파이낸스"
    if data is None:
        try:
            data = fetch(list(info), (now - timedelta(days=560)).strftime("%Y-%m-%d"))
        except Exception as e:  # noqa: BLE001
            log.warning("야후 일봉: %s", e)
        if data is None or len(data[2]) < 120:
            data, src = fetch_naver(info, list(info), 560), "네이버 증권"
    dates, idx, codes, P, V = data
    if len(codes) < 60:
        raise RuntimeError(f"거래대금 상위 종목 시세가 모자람({len(codes)})")
    if dates[-1] == ny.strftime("%Y-%m-%d") and ny.strftime("%H:%M") < "16:10":      # 아직 끝나지 않은 장
        dates, idx, P, V = dates[:-1], idx[:-1], P[:, :-1], V[:, :-1]
    P = P.copy()
    for i, c in enumerate(codes):                  # 장이 끝난 직후 야후의 그날 종가가 어긋날 때가 있어 네이버 종가로 맞춘다
        x = info.get(c) or {}
        if x.get("price") and str(x.get("price_time") or "")[:10] == dates[-1] and abs(x["price"] / P[i, -1] - 1) < 0.25:
            P[i, -1] = x["price"]
    R, t = Ranker(P, V), len(dates) - 1
    rk, week = R.rank(t), R.rank(t - 5)
    op = {i: ai_out[c] for i, c in enumerate(codes) if c in (ai_out or {})}
    no = {i for i, x in op.items() if x["label"] != aipicks.WAIT}
    b, wb = buys(rk, no=no), buys(week, no=no)
    w = [round(x * 100 * (HALF if i in op else 1)) for i, x in zip(b, R.weights(b, t))]
    was, busy, pos = {i: k + 1 for k, (i, _) in enumerate(week)}, {int(i): k + 1 for k, i in enumerate(R.pool(t))}, {i: k for k, (i, _) in enumerate(rk)}

    def row(i: int) -> dict:
        c, p, k = codes[i], P[i], pos[i]
        x = info.get(c) or {}
        d = p[t - VN + 1:t + 1] / p[t - VN:t] - 1
        j, px = int(np.nanargmax(np.abs(d))), float(x.get("price") or p[t])
        g = [float(p[t - SKIP] / p[t - a] - 1) * 100 for a in LOOKS if p[t - a] == p[t - a]]
        pc = lambda v: round(float(v) * 100, 1)  # noqa: E731
        ma = float(p[t - MA + 1:t + 1].mean())
        return {"rank": k + 1, "code": c, "rcode": x.get("rcode"), "name": short(x.get("name")) or c, "eng": x.get("eng"), "industry": x.get("sector"), "sector": us.broad_sector(x.get("sector")),
                "price": round(px, 2), "change_pct": x.get("change_pct"), "close": round(float(p[t]), 2), "act": "buy" if i in b else "skip" if i in no else "keep" if k < KEEP else "sell", "ai": op.get(i), "half": i in b and i in op,
                "w": w[b.index(i)] if i in b else 0, "seat": round(WEIGHTS[b.index(i)] * 100) if i in b else 0, "up": rk[k][1], "was": was.get(i), "new": i in b and i not in wb,
                "mom": round(sum(g) / len(g)), "r1w": pc(p[t] / p[t - 5] - 1), "r1m": pc(p[t] / p[t - 21] - 1), "r3m": pc(p[t] / p[t - 63] - 1), "r12m": pc(p[t] / p[t - 251] - 1),
                "ma200": round(ma, 2), "gap200": pc(p[t] / ma - 1), "gap50": pc(p[t] / p[t - 49:t + 1].mean() - 1), "high": pc(p[t] / np.nanmax(p[t - 251:t + 1]) - 1),
                "vol": round(R.vol(i, t) * 100), "day": pc(np.nanmedian(np.abs(d[-60:]))), "dv": round(float(R.dv[i, t] - R.dv[i, t - DVN]) / DVN), "dv_rank": busy[i],
                "jump": [dates[t - VN + 1 + j], pc(d[j])], "stop": round(px * (1 - STOP), 2)}
    more = [i for i in buys(rk, 5, no) if i not in b]                  # 다음 후보 둘
    show = sorted({i for i, _ in rk[:10]} | set(b) | set(more) | set(wb), key=lambda i: pos.get(i, 999))
    rows = [row(i) for i in show if i in pos]
    ret = {i: P[i, t - 59:t + 1] / P[i, t - 60:t] - 1 for i in b}
    cor = [float(np.corrcoef(ret[x], ret[y])[0, 1]) for a_, x in enumerate(b) for y in b[a_ + 1:]]
    tick = [x["price_time"] for x in L if x.get("price_time")]
    out = {"last": dates[t], "week_ago": dates[t - 5], "src": src, "n_prices": len(codes), "k": len(WEIGHTS), "pool": POOL, "keep": KEEP, "stop_pct": round(STOP * 100), "vcap": round(VCAP * 100),
           "rows": rows, "buy": [codes[i] for i in b], "next": [codes[i] for i in more], "gone": [short((info.get(codes[i]) or {}).get("name")) or codes[i] for i in wb if i not in b and pos.get(i, 999) >= KEEP],
           "cash_pct": 100 - sum(w), "corr": round(sum(cor) / len(cor), 2) if cor else None, "spx_gap200": round(float(idx[t] / idx[t - MA + 1:t + 1].mean() - 1) * 100, 1),
           "at": max(tick) if tick else None, "holidays": holidays(ny.year) + holidays(ny.year + 1)}
    log.info("초고수익형 %s 종가: 지금 살 종목 %s · 현금 %d · 순위 %s", dates[t], [(x["code"], x["w"]) for x in rows if x["act"] == "buy"], out["cash_pct"], [(x["code"], x["act"], x["gap200"]) for x in rows])
    return out


def short(name: str | None) -> str:
    """'AMD(어드밴스드 마이크로 디바이시스)' → 'AMD'"""
    return (name or "").split("(")[0].strip()


def holidays(y: int) -> list[str]:
    """뉴욕증권거래소가 쉬는 날(규칙으로 계산. 갑작스러운 휴장은 알 수 없다)"""
    def nth(m, wd, n):                             # m월의 n번째 wd요일(n=-1 이면 마지막)
        if n > 0:
            d = date(y, m, 1)
            return d + timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
        d = date(y, m + 1, 1) - timedelta(days=1)
        return d - timedelta(days=(d.weekday() - wd) % 7)

    def observed(d):                               # 토요일이면 금요일, 일요일이면 월요일에 쉰다
        return d + timedelta(days={5: -1, 6: 1}.get(d.weekday(), 0))
    a, b, c = y % 19, y // 100, y % 100            # 부활절(그레고리력) → 이틀 전이 성금요일
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    easter = date(y, (h + k - 7 * m + 114) // 31, (h + k - 7 * m + 114) % 31 + 1)
    new = date(y, 1, 1)
    out = [new if new.weekday() != 5 else None, nth(1, 0, 3), nth(2, 0, 3), easter - timedelta(days=2), nth(5, 0, -1), observed(date(y, 6, 19)), observed(date(y, 7, 4)),
           nth(9, 0, 1), nth(11, 3, 4), observed(date(y, 12, 25))]
    if new.weekday() == 6:
        out[0] = date(y, 1, 2)
    return [d.isoformat() for d in out if d]


def ro(name: str) -> str:
    """이름 + (으)로"""
    c = name.split("(")[0].strip()[-1:]
    k = (ord(c) - 0xAC00) % 28 if "가" <= c <= "힣" else 1 if c.upper() in "MN" else 0
    return name + ("으로" if k not in (0, 8) else "로")


def load_notes(today: date, days: int = 60) -> dict[str, dict]:
    """조사한 지 60일이 안 된 메모만"""
    import yaml
    d = yaml.safe_load(NOTES.read_text(encoding="utf-8")) if NOTES.exists() else {}
    return {c: n for c, n in (d or {}).items() if 0 <= (today - date.fromisoformat(n["at"])).days <= days}


def explain(h: dict, recs: dict[str, dict], cal: dict[str, dict] | None = None, notes: dict[str, dict] | None = None) -> None:
    """순위표의 종목마다 한 줄 이유(tag)·사는 이유(why)·조심할 점(care)을 실제 숫자로 붙인다. recs: us.collect 의 종목 기록, cal: 실적 발표일, notes: 기사로 찾은 배경"""
    pc = lambda v, d=0: f"{v:+.{d}f}%"  # noqa: E731
    by = {x["code"]: x for x in h["rows"]}
    nxt = by.get((h["next"] or [None])[0])
    for x in h["rows"]:
        r, why, care = recs.get(x["code"]) or {}, [], []
        tag = f"{h['pool']}종목 중 {x['rank']}위(9~13개월 {pc(x['mom'])})"
        why.append(f"최근 한 달을 뺀 9~13개월 상승률이 평균 {pc(x['mom'])}로, 미국에서 가장 많이 거래되는 {h['pool']}종목 중 {x['rank']}위")
        g, qg, fg, rv, n, cons = r.get("q_rev_g"), r.get("q_g"), r.get("fwd_rev_g"), r.get("rev90"), r.get("n_est"), r.get("consensus")
        if g is not None and (g >= 0.1 or g < 0):
            (why if g > 0 else care).append(f"최근 분기 매출이 1년 전보다 {pc(g * 100)}" + (f", 이익은 {pc(qg * 100)}" if qg is not None and g > 0 and qg >= 0.1 else ""))
            tag += f", 최근 분기 매출 {pc(g * 100)}" if g > 0 else ""
        if fg is not None and n and (fg >= 0.1 or fg < 0):
            (why if fg > 0 else care).append(f"내년 매출도 {pc(fg * 100)} 늘어날 것으로 애널리스트 {n}명이 예상" if fg > 0 else f"내년 매출은 {pc(fg * 100)}로 줄어들 것으로 애널리스트 {n}명이 예상")
        if rv is not None and abs(rv) >= 0.05:
            (why if rv > 0 else care).append(f"내년 이익 추정치가 석 달 새 {pc(rv * 100)}")
        u = (cons / x["price"] - 1) * 100 if cons else None
        if u is not None and u >= 10:
            why.append(f"애널리스트 평균 목표가 ${cons:,.0f}까지 {pc(u)}")
        if x["r1m"] >= 5 and x["gap50"] > 0:
            why.append(f"최근 한 달도 {pc(x['r1m'])}로 힘이 꺾이지 않음")
        now200 = (x["price"] / x["ma200"] - 1) * 100
        if x["act"] == "buy" and now200 < 3:
            to = f"다음 순위 {ro(nxt['name'])} 바뀜" if nxt else "이 자리는 현금으로 둠"
            care.append(f"200일 평균(${x['ma200']:,.0f})에 붙어 있음({pc(now200, 1)}). 종가가 그 아래면 {to}")
        if u is not None and u <= -5:
            care.append(f"증권사 평균 목표가(${cons:,.0f})보다 이미 {(x['price'] / cons - 1) * 100:.0f}% 비쌈")
        if x["gap200"] >= 60:
            care.append(f"200일 평균보다 {x['gap200']:.0f}% 위라 꺾이면 낙폭이 클 자리")
        if abs(x["jump"][1]) >= 40:
            d_ = x["jump"][0]
            care.append(f"{int(d_[:4])}년 {int(d_[5:7])}월 {int(d_[8:10])}일 하루에 {pc(x['jump'][1])}. 이 한 번의 사건이 순위를 만듦")
        if x["up"] and x["gap50"] < 0:
            care.append(f"50일 평균보다 {-x['gap50']:.0f}% 아래라 짧게 보면 꺾인 상태")
        if x["r1m"] <= -15:
            care.append(f"한 달 새 {pc(x['r1m'])}")
        if r.get("loss"):
            care.append("지난 회계연도 적자")
        if (r.get("per") or 0) > 60 and not (u is not None and u <= -5):
            care.append(f"PER {r['per']:.0f}배")
        c = (cal or {}).get(x["code"]) or {}
        if c.get("date"):
            x["earn"], x["earn_est"] = c["date"], bool(c.get("est"))
        x.update(tag=tag, why=why[:5], care=care[:4], consensus=cons, dear=round(-u) if u is not None and u <= -5 else None, about=r.get("summary"), note=(notes or {}).get(x["code"]), grade=(r.get("score") or {}).get("grade"))
    sec: dict[str, list] = {}
    for c in h["buy"]:
        sec.setdefault(by[c]["sector"], []).append(by[c]["name"])
    h["same"] = next(([k, v] for k, v in sec.items() if len(v) > 1), None)


def monthly(nav: np.ndarray, D: list[str]) -> tuple[list[str], list[float]]:
    last = {}
    for d, v in zip(D, nav):
        last[d[:7]] = round(float(v), 4)
    return list(last), list(last.values())


def situations(R: Ranker, idx: np.ndarray, dates: list[str], t0: int) -> dict:
    """과거에 '사는 3종목'이던 모든 날: 다음 날 사서 한 달(21일)·석 달(63일) 뒤 수익률을, 200일 평균과의 거리와 S&P500 추세로 나눠 본다"""
    P, T, rows = R.P, len(dates), []
    m = np.array([idx[max(0, t - MA + 1):t + 1].mean() for t in range(T)])
    for t in range(t0, T - 22):
        for i in buys(R.rank(t)):
            a = P[i, t + 1]
            rows.append((P[i, t] / P[i, t - MA + 1:t + 1].mean() - 1, P[i, t + 22] / a - 1, P[i, t + 64] / a - 1 if t + 64 < T else np.nan, idx[t] >= m[t], i * 1000 + int(dates[t][:4]) % 100 * 12 + int(dates[t][5:7])))
    A = np.array(rows, float)

    def st(q) -> dict:
        x, y = A[q, 1], A[q, 2]
        y = y[~np.isnan(y)]
        f = lambda v: round(float(v) * 100, 1)  # noqa: E731
        return {"n": len(set(A[q, 4])), "win1": round(float(np.mean(x > 0)) * 100), "med1": f(np.median(x)), "avg1": f(x.mean()), "lo1": f(np.percentile(x, 10)), "hi1": f(np.percentile(x, 90)),
                "win3": round(float(np.mean(y > 0)) * 100), "med3": f(np.median(y)), "lo3": f(np.percentile(y, 10)), "hi3": f(np.percentile(y, 90))}
    cuts = ((0, 25), (25, 50), (50, 100), (100, None))
    g = A[:, 0] * 100
    gap = [{"lo": a, "hi": b, **st(q)} for a, b in cuts for q in [(g >= a) & (g < (b or 1e9))] if q.sum() >= 30]
    return {"all": st(np.ones(len(A), bool)), "gap": gap, "mkt": {k: st(q) for k, q in (("up", A[:, 3] == 1), ("down", A[:, 3] == 0)) if q.sum() >= 30}}


def run(out: Path | None, data=None, names: dict[str, str] | None = None) -> dict:
    if data is None:
        want = load_codes()         # 미국 장이 끝난 날 저녁에는 야후의 그날 종가가 가끔 어긋나서 하루 전까지만 쓴다
        data = fetch(want, START, before=datetime.now(NY).strftime("%Y-%m-%d"))
        log.info("야후 일봉 %d/%d종목 · 못 받음 %s", len(data[2]), len(want), sorted(set(want) - set(data[2]))[:30])
        if len(data[2]) < 0.93 * len(want):
            raise RuntimeError(f"야후 일봉이 모자람({len(data[2])}/{len(want)}) — 지난 결과를 그대로 둔다")
    dates, idx, codes, P, V = data
    R = Ranker(P, V)
    t0 = next(i for i in range(len(dates)) if i >= max(LOOKS) + 2 and dates[i] >= "1999-06-30")
    r0 = next(i for i in range(len(dates)) if dates[i] >= RECENT and i >= t0)
    D = dates[t0:]
    CH = [check_days(dates, w) for w in range(5)]
    log.info("초고수익형 백테스트: %d종목 · %s~%s", len(codes), D[0], D[-1])

    def cells(checks=None, pools=(40, 50, 60), **k) -> dict:
        """후보 수 40·50·60 × 확인 요일 5가지로 돌려: 2017년부터 연수익(가운데·최저·최고), 1999~2017 가운데, 2017년부터 최대 손실 가운데"""
        a = [summary(simulate(R, c, r0, pool=n, **k)[0], dates[r0:]) for c in checks or CH for n in pools]
        b = [summary(simulate(R, c, t0, r0, pool=n, **k)[0], dates[t0:r0])["cagr"] for c in checks or CH for n in pools]
        x = sorted(v["cagr"] for v in a)
        return {"mid": round(float(np.median(x)), 1), "lo": x[0], "hi": x[-1], "old": round(float(np.median(b)), 1), "mdd": round(float(np.median([v["mdd"] for v in a])), 1)}
    base = cells()
    log.info("  지금 규칙: %s", base)
    me = [i for i in range(len(dates) - 1) if dates[i][:7] != dates[i + 1][:7]]
    spec = [("손절", [(f"−{x * 100:.0f}%" if x else "없음", {"stop": x}) for x in (None, 0.10, 0.15, 0.20, 0.25, 0.30)]),
            ("크게 흔들리는 종목", [("그대로 다 사기", {"vcap": None}), ("연 60% 넘으면 줄이기", {"vcap": 0.6}), ("연 80% 넘으면 줄이기", {"vcap": 0.8}), ("연 100% 넘으면 줄이기", {}), ("연 120% 넘으면 줄이기", {"vcap": 1.2})]),
            ("급등한 종목", [("그대로 사기", {}), ("하루 50% 넘게 뛴 종목 빼기", {"drop": ("jump", 0.5)}), ("200일 평균보다 60% 넘게 높으면 빼기", {"drop": ("gap", 0.6)}), ("200일 평균보다 100% 넘게 높으면 빼기", {"drop": ("gap", 1.0)})]),
            ("보유 순위", [(f"{x}위까지", {"keep": x}) for x in (3, 4, 5, 6, 8)]),
            ("종목 수", [(f"{len(x)}종목", {"w": x}) for x in ((1.0,), (0.6, 0.4), WEIGHTS, (0.4, 0.3, 0.2, 0.1), (0.35, 0.25, 0.2, 0.12, 0.08))]),
            ("비중", [("50·30·20", {}), ("똑같이", {"w": (1 / 3, 1 / 3, 1 / 3)})]),
            ("후보", [(f"{x}종목", {"pools": (x,)}) for x in (30, 40, 50, 60, 80, 100)]),     # 종목 목록이 '100위 안에 든 적 있는 회사'라 100까지만 정확하다
            ("확인", [("매일", {"checks": [list(range(t0, len(dates)))]}), ("매주", {}), ("매달", {"checks": [[min(d + o, len(dates) - 2) for d in me if d + o >= t0] for o in range(0, 21, 4)]})]),
            ("상승률 기간", [("6개월", {"looks": (126,)}), ("9개월", {"looks": (189,)}), ("12개월", {"looks": (251,)}), ("9~13개월", {})])]
    now_ = {"stop": STOP, "keep": KEEP, "w": WEIGHTS, "pools": (POOL,), "looks": LOOKS, "vcap": VCAP}
    table = []
    for g, L in spec:
        for lab, k in L:
            same = all(now_.get(a) == b for a, b in k.items())
            table.append({"group": g, "label": lab, "now": same, **(base if same and "pools" not in k else cells(**k))})
        log.info("  %s: %s", g, [(x["label"], x["mid"], x["lo"], x["hi"], x["old"], x["mdd"]) for x in table if x["group"] == g])
    # 대표: 요일 5가지 가운데 2017년부터의 연수익이 가운데인 요일
    recs = [simulate(R, c, t0) for c in CH]
    cg = [summary(*cut(x[0], D, RECENT, "2999"))["cagr"] for x in recs]
    mid = int(np.argsort(cg)[len(cg) // 2])
    nav, turn, trades, hold = recs[mid]
    I = idx[t0:] / idx[t0]
    rec, dr = cut(nav, D, RECENT, "2999")
    ir, _ = cut(I, D, RECENT, "2999")
    mm, mv = monthly(nav, D)
    y_rec = years(rec, dr)
    no20 = np.prod([1 + v / 100 for k, v in y_rec.items() if k != "2020"]) ** (1 / ((len(rec) - 1) / 252 - 1)) - 1

    def roll(v: np.ndarray, n: int) -> dict:
        x = v[n:] / v[:-n] - 1
        return {"win": round(float(np.mean(x > 0)) * 100), **{k: round(float(np.percentile(x, q)) * 100) for k, q in (("mid", 50), ("lo", 10), ("hi", 90), ("min", 0))}}
    tr = np.array([(x[3], x[1] - x[0], x[4]) for y in recs for x in y[2]], float)
    nm = {c: short(n) or c for c, n in (names or {}).items()}
    res = {"generated_at": now_kst().strftime("%Y-%m-%d %H:%M KST"), "from": D[0], "to": D[-1], "n_stocks": len(codes),
           "rule": {"pool": POOL, "k": len(WEIGHTS), "w": [round(x * 100) for x in WEIGHTS], "keep": KEEP, "stop": round(STOP * 100), "vcap": round(VCAP * 100), "cost": COST * 100, "day": DAYS[mid]},
           "recent": {"from": dr[1][:7], **summary(rec, dr), "after_tax": after_tax(y_rec, (len(rec) - 1) / 252), "without_2020": round(float(no20) * 100, 1), "spx": summary(ir, dr),
                      "half": [summary(*cut(nav, D, RECENT, "2021-12"))["cagr"], summary(*cut(nav, D, "2022-01", "2999-12"))["cagr"]], "range": [min(cg), max(cg)]},
           "days": [{"day": d, "recent": c, "all": summary(x[0], D)["cagr"]} for d, c, x in zip(DAYS, cg, recs)],
           "all": {**summary(nav, D), "spx": summary(I, D)},
           "eras": [{"name": n, **{k: v for k, v in summary(*cut(nav, D, a, b)).items() if k != "under_years"}, "spx": summary(*cut(I, D, a, b))["cagr"]} for n, a, b in ERAS],
           "years": years(nav, D), "spx_years": years(I, D), "months": mm, "nav": mv, "spx_nav": monthly(I, D)[1], "turnover_ann": round(turn * 100), "base": base, "table": table, "search": SEARCH,
           "trades": {"n": len(tr), "win": round(float(np.mean(tr[:, 0] > 0)) * 100), "gain": round(float(tr[tr[:, 0] > 0, 0].mean()) * 100), "loss": round(float(tr[tr[:, 0] <= 0, 0].mean()) * 100),
                      "days": int(np.median(tr[:, 1])), "stopped": round(float(np.mean(tr[:, 2])) * 100), "per_year": round(len(trades) / ((len(nav) - 1) / 252), 1)},
           "roll": {"y1": roll(nav, 252), "y3": roll(nav, 756), "spx1": roll(I, 252)}, "cases": situations(R, idx, dates, t0),
           "log": [{"in": dates[a], "out": dates[b], "name": nm.get(codes[i], codes[i]), "r": round(x * 100, 1), "stop": bool(z)} for a, b, i, x, z in trades[-24:]]
           + [{"in": dates[a], "out": None, "name": nm.get(codes[i], codes[i]), "r": round(float(P[i, -1] / p - 1) * 100, 1), "stop": False} for i, (a, p, _) in hold.items()]}
    log.info("대표 %s요일 | 최근 %s | 전체 %s | 요일 %s | 시대 %s | 거래 %s | 1년 %s | 상황 %s", DAYS[mid], res["recent"], res["all"], cg, res["eras"], res["trades"], res["roll"], res["cases"])
    if out:
        out.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return res


def load_codes() -> list[str]:
    return json.loads(CODES.read_text(encoding="utf-8"))


def main(argv=None) -> int:
    import logging

    from . import us
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "backtest_hot.json"))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    names = {}
    try:        # 지금 거래가 많은 종목을 목록에 보탠다
        old = load_codes()
        L = busiest(us.fetch_listing(12), old)
        names = {x["code"]: x["name"] for x in L}
        CODES.write_text(json.dumps(sorted(set(old) | {x["code"] for x in L[:120] if x.get("trade_usd")}), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log.warning("해외 목록: %s", e)
    run(Path(a.out), names=names)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
