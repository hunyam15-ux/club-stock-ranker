"""초고위험형: 미국에서 가장 많이 거래되는 50종목 가운데 12개월 상승률 1~3위를 3분의 1씩, 매달 교체.

왜 이 규칙인가(2026-12-31, 사용자 요청 '백테스트 연 40% 이상')
- 연 40%를 넘는 방식을 찾으려고 미국·국내 종목 고르기와 나스닥 배수 8,118가지를 돌렸다(SEARCH). 넘은 것은 2%뿐이고,
  앞 5년 성적이 가장 좋던 100가지는 뒤 5년에 크게 내려왔다 → 1등을 가져다 쓰면 숫자만 좋다.
- 그래서 점수식을 새로 맞추지 않고, 교과서에 나오는 모멘텀(최근 1개월을 뺀 12개월 상승률)을 그대로 쓴다. 고른 것은 세 가지뿐:
  후보 50(거래대금 순), 3종목, 매달. 이 셋을 바꿨을 때 결과가 얼마나 흔들리는지(grid)를 늘 함께 낸다.
- 1999년부터의 성적(닷컴 붕괴·2008년 포함)을 같은 크기로 보여 준다. 최근 10년 숫자만 보면 위험을 놓친다.

자료: 야후 파이낸스 일봉(yfinance, 분할이 가격·거래량에 반영됨). 지금도 상장된 회사뿐이라 망하거나 인수된 회사가 빠져 있다(생존편향).
신호는 그날 종가, 매매는 다음 거래일 종가, 비용은 매수·매도 각각 0.15%. 달러 기준, 배당·환율·세금 제외(세금을 뺀 값은 따로).
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from .util import log, now_kst

ROOT = Path(__file__).resolve().parents[1]
CODES = ROOT / "data" / "hot_codes.json"          # 한 번이라도 거래대금 100위 안에 든 적 있는 종목(해마다 늘어난다)
POOL, K, LOOK, SKIP, MA, DVN = 50, 3, 251, 20, 200, 60
COST, RF, TAX = 0.0015, 0.025, 0.22
DROP = {"KDP"}                                    # 2018년 특별배당(주당 103.75달러) 때문에 가격만 보면 하루 -82%로 보인다
START, RECENT = "1998-01-01", "2017-05"
ERAS = (("1999~2009", "1999-07", "2009-12"), ("2010~2017년 봄", "2010-01", "2017-04"), ("2017년 봄~", RECENT, "2999-12"))
# 2026-12-31에 한 번 돌린 전수 비교(기간 2017-05~2026-12). split: 앞 절반(~2021) 성적순 묶음의 앞·뒤 절반 연수익. 자세한 과정은 docs/HANDOFF.md
SEARCH = {"at": "2026-12-31", "n": 8118, "over40": 167, "random_n": 3000, "random_mid": 6.2, "random_best": 33.8,
          "split": [["미국 1~10등", 133.8, 44.3], ["미국 1~100등", 79.2, 24.5], ["국내 1~10등", 80.8, -18.0], ["국내 1~100등", 44.9, 6.3], ["나스닥 배수 1~10등", 50.3, 10.5]]}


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
    def __init__(self, P: np.ndarray, V: np.ndarray):
        self.P, self.memo = P, {}
        self.dv = np.cumsum(np.nan_to_num(P * V), axis=1)

    def rank(self, t: int, pool: int = POOL) -> list[tuple[int, float, bool]]:
        """t일 종가까지만 보고: 60일 거래대금 상위 pool 종목을 12개월 상승률(최근 1개월 제외) 순으로 [(종목번호, 상승률, 200일 평균 위인가)]"""
        if (t, pool) not in self.memo:
            P = self.P
            ok = ~np.isnan(P[:, t - LOOK]) & ~np.isnan(P[:, t])
            x = np.where(ok, self.dv[:, t] - self.dv[:, t - DVN], -1.0)
            top = np.argsort(-x)[:pool]
            top = top[x[top] > 0]
            mom = P[top, t - SKIP] / P[top, t - LOOK] - 1
            up = P[top, t] >= P[top, t - MA + 1:t + 1].mean(axis=1)
            self.memo[t, pool] = [(int(top[i]), float(mom[i]), bool(up[i])) for i in np.argsort(-mom)]
        return self.memo[t, pool]

    def pick(self, t: int, k: int = K, pool: int = POOL) -> list[tuple[int, float]]:
        return [(i, m) for i, m, up in self.rank(t, pool) if up][:k]


def month_ends(dates: list[str]) -> list[int]:
    return [i for i in range(len(dates) - 1) if dates[i][:7] != dates[i + 1][:7]]


def week_ends(dates: list[str]) -> list[int]:
    w = [datetime.fromisoformat(d).isocalendar()[:2] for d in dates]
    return [i for i in range(len(w) - 1) if w[i] != w[i + 1]]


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


# ------------------------------------------------------------------ 지금 담을 종목
def signal_index(dates: list[str], now: datetime) -> int:
    """지난달 마지막 거래일. now 는 뉴욕 시각 — 달이 바뀌었으면 자료의 마지막 날이 곧 지난달 마지막 거래일일 수 있다"""
    ym = now.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m")
    return max(i for i, d in enumerate(dates) if d[:7] < ym)


def current(listing: list[dict], now: datetime | None = None, data=None) -> dict:
    """사이트에 보여 줄 이번 달 3종목과 '지금 다시 고르면'. listing: us.fetch_listing 결과(오늘 거래대금이 큰 순으로 추린다)"""
    from . import us
    now = now or now_kst()
    L = busiest(listing, load_codes())
    if sum(1 for x in L if x.get("trade_usd")) >= 100:
        L = L[:180]
    else:                                          # 거래량이 비어 있는 시간이면 시가총액 순으로 넉넉히
        L = sorted(L, key=lambda x: -(x["mcap_usd"] or 0))[:300]
    info = {x["code"]: x for x in L}
    busy = list(info)
    src = "야후 파이낸스"
    if data is None:
        try:
            data = fetch(busy, (now - timedelta(days=560)).strftime("%Y-%m-%d"))
        except Exception as e:  # noqa: BLE001
            log.warning("야후 일봉: %s", e)
        if data is None or len(data[2]) < 120:
            data, src = fetch_naver(info, busy, 560), "네이버 증권"
    dates, _, codes, P, V = data
    if len(codes) < 60:
        raise RuntimeError(f"거래대금 상위 종목 시세가 모자람({len(codes)})")
    r, s, t = Ranker(P, V), signal_index(dates, now), len(dates) - 1

    def row(i, m, day):
        c, x = codes[i], info.get(codes[i]) or {}
        return {"code": c, "name": x.get("name") or c, "sector": us.broad_sector(x.get("sector")), "price": x.get("price") or round(float(P[i, t]), 2),
                "change_pct": x.get("change_pct"), "mom_pct": round(m * 100, 1),
                "since_pct": round(float(P[i, t] / P[i, day + 1] - 1) * 100, 1) if day + 1 <= t else None,
                "gap200_pct": round(float(P[i, t] / P[i, t - MA + 1:t + 1].mean() - 1) * 100, 1)}
    hold = r.pick(s)
    nxt = r.pick(t)
    out = {"signal": dates[s], "trade": dates[s + 1] if s + 1 <= t else None, "last": dates[t], "k": K, "pool": POOL,
           "hold": [{**row(i, m, s), "weight_pct": round(100 / K, 1)} for i, m in hold], "cash_pct": round(100 - len(hold) * 100 / K, 1),
           "now": [row(i, m, t) for i, m in nxt], "skipped": [row(i, m, s) for i, m, up in r.rank(s)[:8] if not up][:3], "n_prices": len(codes), "src": src}
    log.info("초고위험형 %s 기준: %s · 지금 다시 고르면 %s", dates[s], [(x["code"], x["mom_pct"]) for x in out["hold"]], [x["code"] for x in out["now"]])
    return out


# ------------------------------------------------------------------ 백테스트
def simulate(R: Ranker, days: list[int], t0: int, k: int = K, pool: int = POOL, cost: float = COST):
    """매일 순자산(1에서 시작), 연 회전율, 신호일별 보유. 모자라는 자리는 현금(연 2.5%)"""
    P, T = R.P, R.P.shape[1]
    rf = (1 + RF) ** (1 / 252) - 1
    nav, w, cash, turn, holds = [1.0], {}, 1.0, 0.0, {}
    sig = {d + 1: d for d in days if d >= t0 and d + 1 < T}
    for t in range(t0 + 1, T):
        w = {i: v * P[i, t] / P[i, t - 1] for i, v in w.items()}
        cash *= 1 + rf
        tot = sum(w.values()) + cash
        if t in sig:
            new = {i: tot / k for i, _ in R.pick(sig[t], k, pool)}
            tr = sum(abs(new.get(i, 0) - w.get(i, 0)) for i in set(new) | set(w))
            turn += tr / tot / 2
            cash = tot - sum(new.values()) - tr * cost
            w, tot = new, tot - tr * cost
            holds[sig[t]] = list(new)
        nav.append(tot)
    return np.array(nav), turn / ((T - t0) / 252), holds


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


def monthly(nav: np.ndarray, D: list[str]) -> tuple[list[str], list[float]]:
    last = {}
    for d, v in zip(D, nav):
        last[d[:7]] = round(float(v), 4)
    return list(last), list(last.values())


def run(out: Path | None, data=None, names: dict[str, str] | None = None) -> dict:
    if data is None:
        want = load_codes()         # 미국 장이 끝난 날 저녁에는 야후의 그날 종가가 가끔 어긋나서 하루 전까지만 쓴다
        data = fetch(want, START, before=datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d"))
        log.info("야후 일봉 %d/%d종목 · 못 받음 %s", len(data[2]), len(want), sorted(set(want) - set(data[2]))[:30])
        if len(data[2]) < 0.93 * len(want):
            raise RuntimeError(f"야후 일봉이 모자람({len(data[2])}/{len(want)}) — 지난 결과를 그대로 둔다")
    dates, idx, codes, P, V = data
    R = Ranker(P, V)
    me = [d for d in month_ends(dates) if d >= LOOK + 2 and dates[d] >= "1999-06"]
    t0, last = me[0], len(dates) - 2
    D = dates[t0:]
    log.info("초고위험형 백테스트: %d종목 · %s~%s", len(codes), D[0], D[-1])
    timing = [("월말", me)] + [(f"월말+{o}일", [min(d + o, last) for d in me]) for o in (5, 10, 15)] + [("매주", [d for d in week_ends(dates) if d >= t0])]
    grid = []

    def add(label, k, pool):
        cells = []
        for nm, days in timing:
            nav, _, _ = simulate(R, days, t0, k, pool)
            a, da = cut(nav, D, RECENT, "2999")
            cells.append({"t": nm, "recent": summary(a, da)["cagr"], "all": summary(nav, D)["cagr"], "mdd": summary(nav, D)["mdd"]})
        grid.append({"label": label, "k": k, "pool": pool, "cells": cells})
        log.info("  %s: %s", label, [(c["t"], c["recent"], c["all"], c["mdd"]) for c in cells])
    for k in (1, 2, 3, 4, 5, 8):
        add(f"{k}종목", k, POOL)
    for pool in (30, 100):          # 종목 목록이 '100위 안에 든 적 있는 회사'라 100까지만 정확하다
        add(f"{K}종목 · 후보 {pool}", K, pool)
    nav, turn, holds = simulate(R, me, t0)
    I = idx[t0:] / idx[t0]
    rec, dr = cut(nav, D, RECENT, "2999")
    ir, _ = cut(I, D, RECENT, "2999")
    yr, yi = years(nav, D), years(I, D)
    mm, mv = monthly(nav, D)
    base = [c for g in grid if g["pool"] == POOL and g["k"] == K for c in g["cells"]]
    y_rec = {k: v for k, v in years(rec, dr).items()}
    no20 = np.prod([1 + v / 100 for k, v in y_rec.items() if k != "2020"]) ** (1 / ((len(rec) - 1) / 252 - 1)) - 1
    nm, ks = names or {}, sorted(holds)
    H = []                                         # 최근 24번: 담은 달, 종목, 다음 교체일까지의 수익률
    for d, nxt in list(zip(ks, ks[1:] + [None]))[-24:]:
        z = nav[(nxt + 1 if nxt is not None else len(dates) - 1) - t0] / nav[d + 1 - t0] - 1
        H.append({"m": dates[d + 1][:7], "c": [nm.get(codes[i], codes[i]) for i in holds[d]], "r": round(float(z) * 100, 1)})
    res = {"generated_at": now_kst().strftime("%Y-%m-%d %H:%M KST"), "from": D[0], "to": D[-1], "n_stocks": len(codes), "rule": {"pool": POOL, "k": K, "cost": COST * 100},
           "recent": {"from": dr[1][:7], **summary(rec, dr), "after_tax": after_tax(y_rec, (len(rec) - 1) / 252), "without_2020": round(float(no20) * 100, 1), "spx": summary(ir, dr),
                      "half": [summary(*cut(nav, D, RECENT, "2021-12"))["cagr"], summary(*cut(nav, D, "2022-01", "2999-12"))["cagr"]],
                      "range": [min(c["recent"] for c in base), max(c["recent"] for c in base)]},
           "all": {**summary(nav, D), "spx": summary(I, D), "range": [min(c["all"] for c in base), max(c["all"] for c in base)]},
           "eras": [{"name": n, **{k: v for k, v in summary(*cut(nav, D, a, b)).items() if k != "under_years"}, "spx": summary(*cut(I, D, a, b))["cagr"]} for n, a, b in ERAS],
           "years": yr, "spx_years": yi, "months": mm, "nav": mv, "spx_nav": monthly(I, D)[1], "turnover_ann": round(turn * 100), "grid": grid, "search": SEARCH,
           "holds": H}
    log.info("최근 %s | 전체 %s | 시대 %s", res["recent"], res["all"], res["eras"])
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
