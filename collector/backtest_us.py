"""미국 대형주 '계속 갈아타기' 백테스트 → site/data/backtest_us.json

- 매달(또는 매주) 그 시점 시총 상위 100종목에서 추세 점수로 상위 8종목을 다시 고른다. 비중은 사이트와 같은 점수 집중형.
- 과거 시점의 재무·이익 전망은 무료로 받을 수 없다 → 성장·퀄리티·가치는 빼고 '추세 25 : 안정성 5' 만으로 고른다.
  즉 사이트 점수 전체가 아니라 '주가가 가리키는 쪽으로 갈아타기'의 검증이다.
- 그 시점 시총 ≈ 수정주가 × 지금 주식 수(근사). 지금 시총이 작아진 회사도 넣으려고 상장사 목록을 넓게 받지만,
  인수·상장폐지된 회사는 빠져 있어 생존편향이 조금 남는다 → 같은 후보를 똑같이 나눠 산 '후보 평균'과 비교해야 공정하다.
- 변곡점 규칙: 종가가 200일 평균 아래면 팔고 다시 올라설 때까지 담지 않는다(가장 흔한 값, 결과를 보고 고르지 않음).
- 신호는 그날 종가, 매매는 다음 거래일 종가. 달러 기준·배당 제외·세금 제외.
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import numpy as np

from . import strategy, us
from .backtest import collapse_offsets, split_stats, stats
from .util import log, now_kst

ROOT = Path(__file__).resolve().parents[1]
BIG = ["NVDA", "AAPL", "GOOGL", "META", "TSLA", "AMZN", "MSFT"]
SIZE, POOL, MA = 8, 100, 200


def load(start: str, min_busd: float = 3.0, pages: int = 12, workers: int = 10):
    uni = us.pick_universe(us.fetch_listing(pages), min_busd)
    days = (date.today() - date.fromisoformat(start)).days + 420

    def one(u):
        for _ in range(2):
            try:
                return u, us.fetch_daily(u["rcode"], days)
            except Exception:  # noqa: BLE001
                continue
        return u, None
    with ThreadPoolExecutor(max_workers=workers) as ex:
        got = list(ex.map(one, uni))
    spx = us.fetch_daily(".INX", days, index=True)
    return got, spx


def matrix(got, spx):
    dates = [r[0] for r in spx]
    ix = {d: i for i, d in enumerate(dates)}
    codes, names, rows, shares, bad = [], {}, [], [], []
    for u, dd in got:
        if not dd or len(dd) < 130:
            continue
        a = np.full(len(dates), np.nan)
        for r in dd:
            if r[0] in ix:
                a[ix[r[0]]] = r[4]
        ok = np.where(~np.isnan(a))[0]
        if len(ok) < 130:
            continue
        for i in range(ok[0] + 1, len(a)):        # 빈 날은 직전 값
            if np.isnan(a[i]):
                a[i] = a[i - 1]
        rt = a[ok[0] + 1:] / a[ok[0]:-1]
        if np.nanmax(rt) > 3.5 or np.nanmin(rt) < 0.25:   # 액면변경이 반영되지 않은 자료로 의심
            bad.append(u["code"])
            continue
        codes.append(u["code"])
        names[u["code"]] = u["name"]
        rows.append(a)
        shares.append(u["mcap_usd"] / u["price"])
    return dates, codes, names, np.array(rows), np.array(shares), bad


def signal_days(dates: list[str], freq: str) -> list[int]:
    def k(d):
        return d[:7] if freq == "M" else "%d-%02d" % datetime.fromisoformat(d).isocalendar()[:2]
    return [i for i in range(len(dates) - 1) if k(dates[i]) != k(dates[i + 1])]


def pick(t: int, P, shares, codes, ma, prev: set, cycle: bool, fo: dict, hb: float) -> dict[str, float]:
    """t일 종가까지만 보고 {종목: 비중(합 ≤1)}"""
    px = P[:, t]
    old = ~np.isnan(P[:, t - 251]) & ~np.isnan(px)
    mc = np.where(old, px * shares, -1.0)
    top = [i for i in np.argsort(-mc)[:POOL] if mc[i] > 0]
    mom = strategy._pct({i: P[i, t - 20] / P[i, t - 251] - 1 for i in top})
    m3 = strategy._pct({i: px[i] / P[i, t - 62] - 1 for i in top})
    vol = strategy._pct({i: float(np.std(np.diff(np.log(P[i, t - 250:t + 1])))) for i in top}, higher=False)
    sc = {i: (25 * (mom[i] + m3[i]) / 2 + 5 * vol[i]) / 30 for i in top}
    order = sorted((i for i in top if not (cycle and px[i] < ma[i, t])), key=lambda i: -(sc[i] + (hb if codes[i] in prev else 0)))[:SIZE]
    if not order:
        return {}
    w = strategy.focus_weights({codes[i]: sc[i] for i in order}, 100.0, fo)
    return {c: v / 100 * len(order) / SIZE for c, v in w.items()}   # 통과 종목이 모자라면 빈자리는 현금


def simulate(days: list[int], choose, P, codes, t0: int, eq: float, cost: float, rf_d: float):
    """매일 순자산(1에서 시작), 연 회전율, 신호일별 보유. choose(t, prev) → 비중(None 이면 유지)"""
    ci = {c: k for k, c in enumerate(codes)}
    T = P.shape[1]
    nav, w, cash, prev, turn, holds = [1.0], {}, 1.0, set(), 0.0, {}
    sig = {d + 1: d for d in days if t0 <= d}
    for t in range(t0 + 1, T):
        w = {c: v * P[ci[c], t] / P[ci[c], t - 1] for c, v in w.items()}
        cash *= 1 + rf_d
        tot = sum(w.values()) + cash
        if t in sig:
            new = choose(sig[t], prev)
            if new is not None:
                tgt = {c: v * eq * tot for c, v in new.items()}
                tr = sum(abs(tgt.get(c, 0) - w.get(c, 0)) for c in set(tgt) | set(w))
                turn += tr / tot / 2
                cash = tot - sum(tgt.values()) - tr * cost
                w, prev = tgt, set(tgt)
                holds[sig[t]] = dict(sorted(new.items(), key=lambda x: -x[1]))
                tot = sum(w.values()) + cash
        nav.append(tot)
    return np.array(nav), turn / ((T - t0) / 252), holds


def monthly(nav, dates, t0):
    last = {}
    for k, v in enumerate(nav):
        last[dates[t0 + k][:7]] = float(v)
    ms = list(last)
    vals = [last[m] for m in ms]
    r = [b / a - 1 for a, b in zip([1.0] + vals[:-1], vals)]
    return ms, vals, r


def mdd_info(p: np.ndarray):
    pk = np.maximum.accumulate(p)
    lo = int(np.argmin(p / pk - 1))
    hi = int(np.argmax(p[:lo + 1]))
    return float(p[lo] / pk[lo] - 1), hi, lo


def big_names(P, codes, names, ma, dates, t0, mdays, cost, rf_d):
    out = []
    for c in BIG:
        if c not in codes:
            continue
        k = codes.index(c)
        p = P[k, t0:]
        if np.isnan(p).any():
            continue
        dd, hi, lo = mdd_info(p)

        def rule(t, prev, k=k, c=c):
            on = P[k, t] >= ma[k, t]
            return None if on == bool(prev) else ({c: 1.0} if on else {})
        nav, _, holds = simulate(mdays, rule, P, codes, t0, 1.0, cost, rf_d)
        yrs = (len(p) - 1) / 252
        ex = next((d for d in sorted(holds) if d >= t0 + hi and not holds[d]), None)
        out.append({"code": c, "name": names[c], "hold": {"cagr": round(((p[-1] / p[0]) ** (1 / yrs) - 1) * 100, 1), "mdd": round(dd * 100, 1)},
                    "rule": {"cagr": round((nav[-1] ** (1 / yrs) - 1) * 100, 1), "mdd": round(mdd_info(nav)[0] * 100, 1), "trades": len(holds)},
                    "peak": dates[t0 + hi][:7], "trough": dates[t0 + lo][:7],
                    "exit": dates[ex + 1][:7] if ex is not None and ex <= t0 + lo else None,
                    "exit_drop": round((P[k, ex + 1] / p[hi] - 1) * 100, 1) if ex is not None and ex <= t0 + lo else None})
    return out


def run(cfg: dict, out: Path, data=None) -> dict:
    bt = cfg["backtest"]
    got, spx = data or load(bt["start"])
    dates, codes, names, P, shares, bad = matrix(got, spx)
    I = np.array([r[4] for r in spx], float)
    log.info("미국 백테스트: %d종목 · %s~%s · 제외 %s", len(codes), dates[0], dates[-1], bad[:20])
    cs = np.nancumsum(np.nan_to_num(P), axis=1)
    ma = np.full_like(P, np.nan)
    ma[:, MA:] = (cs[:, MA:] - cs[:, :-MA]) / MA
    mdays, wdays = signal_days(dates, "M"), signal_days(dates, "W")
    t0 = next(d for d in mdays if d >= 252 and dates[d] >= "2017-04")     # 국내 백테스트와 같은 시작
    rf = bt.get("cash_yield_pct", 2.5) / 100
    rf_d, rf_m = (1 + rf) ** (1 / 252) - 1, (1 + rf) ** (1 / 12) - 1
    cost, cut = 0.0015, bt.get("split", "2021-12")
    fo, hb = cfg["strategy"]["selection"]["focus"], cfg["strategy"].get("hold_bonus", 0)
    eq = 1 - (cfg["cash"].get("fixed_pct") or 20) / 100

    def chooser(cycle, once=False):
        def f(t, prev):
            if once and prev:
                return None
            return pick(t, P, shares, codes, ma, prev, cycle, fo, hb)
        return f

    def even(t, prev):
        mc = np.where(~np.isnan(P[:, t - 251]), P[:, t] * shares, -1.0)
        return {codes[i]: 1 / POOL for i in np.argsort(-mc)[:POOL] if mc[i] > 0}
    spec = [("ours", "매달 갈아타기", "매달 말 점수 상위 8종목으로 교체", mdays, chooser(False), eq),
            ("cycle", "매달 + 꺾이면 매도", "200일 평균 아래로 내려간 종목은 팔고 담지 않음", mdays, chooser(True), eq),
            ("weekly", "매주 + 꺾이면 매도", "같은 규칙을 매주 적용", wdays, chooser(True), eq),
            ("hold", "안 바꾸고 보유", "2017년 봄에 고른 8종목을 끝까지 보유", mdays, chooser(False, True), eq),
            ("pool", "후보 100종목 똑같이", "고르지 않고 그 시점 시총 상위 100종목을 같은 비중으로(비교 기준)", mdays, even, 1.0)]
    after = [d for d in mdays if d >= t0]
    for vid, nm, n in (("quarterly", "분기마다 + 꺾이면 매도", 3), ("yearly", "1년마다 + 꺾인 종목 제외", 12)):
        for k in range(n):
            spec.append((f"{vid}#{k}", nm, f"{n}개월마다만 교체(시작 달 {n}가지의 가운데 값)",
                         [t0] + [d for j, d in enumerate(after) if j and j % n == k], chooser(True), eq))
    bm, bnav, br = monthly(I[t0:] / I[t0], dates, t0)
    V = {}
    for vid, nm, desc, days, ch, e in spec:
        nav, to, holds = simulate(days, ch, P, codes, t0, e, cost, rf_d)
        ms, vals, r = monthly(nav, dates, t0)
        yr = {}
        for d, h in holds.items():
            yr[dates[d][:4]] = [names[c] for c in list(h)[:4]]
        V[vid] = {"name": nm, "desc": desc, "months": ms, "nav": [round(x, 4) for x in vals], "stats": stats(vals, r, rf_m, br),
                  "split": split_stats(ms, r, br, rf_m, cut), "turnover_ann": round(to * 100),
                  "avg_hold": round(float(np.mean([len(h) for h in holds.values()])), 1), "mdd_daily": round(mdd_info(nav)[0] * 100, 1),
                  "holds": yr if vid in ("ours", "cycle") else None}
        log.info("  %s: %s", nm, V[vid]["stats"])
    V = collapse_offsets(V)
    # '안 바꾸고 보유'는 시작한 날의 운이 전부다 → 첫 2년의 각 달에 시작해, 같은 기간 갈아타기와 비교
    base = simulate(mdays, chooser(True), P, codes, t0, eq, cost, rf_d)[0]
    sweep = []
    for s0 in after[:24]:
        h = simulate(mdays, chooser(False, True), P, codes, s0, eq, cost, rf_d)[0]
        y = (len(h) - 1) / 252
        sweep.append((h[-1] ** (1 / y) - 1, (base[-1] / base[s0 - t0]) ** (1 / y) - 1))
    hs = sorted(x[0] for x in sweep)
    V["hold"].update(range=[round(hs[0] * 100, 1), round(hs[-1] * 100, 1)], median=round(hs[len(hs) // 2] * 100, 1),
                     beat=[int(sum(a > b for a, b in sweep)), len(sweep)])
    log.info("  보유 시작 달 24가지: %s", V["hold"]["range"] + [V["hold"]["median"]] + V["hold"]["beat"])
    res = {"generated_at": now_kst().strftime("%Y-%m-%d %H:%M KST"), "n_stocks": len(codes), "excluded": bad, "variants": V,
           "benchmark": {"name": "S&P500(가격지수)", "months": bm, "nav": [round(x, 4) for x in bnav], "stats": stats(bnav, br, rf_m),
                         "split": split_stats(bm, br, br, rf_m, cut)},
           "big": big_names(P, codes, names, ma, dates, t0, mdays, cost, rf_d),
           "warnings": ["과거 재무 자료가 없어 사이트 점수 중 추세·안정성만으로 고른 결과입니다. 인수되거나 상장폐지된 회사가 빠져 실제보다 좋게 나올 수 있어, "
                        "S&P500보다 '후보 100종목 똑같이'와 비교하는 쪽이 공정합니다."],
           "assumptions": {"split": f"설계 기간 ~{cut}, 검증 기간 그 이후", "rule": "신호는 그날 종가, 매매는 다음 거래일 종가",
                           "cost": "매수·매도 각각 0.15%", "ccy": "달러 기준 · 배당·환율·양도세 제외", "cash": f"채권·현금 {100 - eq * 100:.0f}%, 연 {rf * 100:.1f}%",
                           "cap": "그 시점 시총은 수정주가 × 지금 주식 수로 근사"}}
    out.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return res


def main(argv=None) -> int:
    import logging

    import yaml
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "backtest_us.json"))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8")), Path(a.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
