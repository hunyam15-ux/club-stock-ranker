"""단타 매매법 백테스트 → site/data/backtest_day.json

신호는 daytrade.signals(화면과 같은 함수). 전 종목 일봉(네이버, 약 12년)으로
1) 신호마다 규칙대로 샀다 팔았을 때의 평균·승률(비용 차감), 2) 돈을 5칸으로 나눠 실제로 굴렸을 때의 연수익·최대손실을 낸다.
지금 상장된 종목만 있어 상장폐지된 종목이 빠진다(결과가 실제보다 좋게 나온다).
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import daytrade as D
from . import market, universe
from .backtest import tax_rate
from .util import log, now_kst, session

ROOT = Path(__file__).resolve().parents[1]
SLOTS = 5


def load_panel(sess, count: int = 3000, workers: int = 8, cache: Path | None = None):
    if cache and cache.exists():
        z = np.load(cache, allow_pickle=False)
        return [str(x) for x in z["dates"]], [str(x) for x in z["codes"]], [z[k] for k in "OHLCV"], z["ks"], z["kq"]
    lst = [it for it in universe.fetch_listing(sess)
           if universe.is_excluded({**it, "trading": True}, {"min_mcap_eok": 0, "min_trade_value_mil": 0}) is None]
    ks = market.fetch_daily(sess, "KOSPI", count)
    kq = {r[0]: r[4] for r in market.fetch_daily(sess, "KOSDAQ", count)}
    dates = [r[0] for r in ks]
    ix = {d: i for i, d in enumerate(dates)}

    def one(it):
        try:
            dd = market.fetch_daily(session(), it["code"], count)
        except Exception:  # noqa: BLE001
            return None
        a = np.full((5, len(dates)), np.nan, dtype=np.float32)
        for r in dd:
            j = ix.get(r[0])
            if j is not None:
                a[:, j] = r[1:6]
        return a
    with ThreadPoolExecutor(max_workers=workers) as ex:
        got = list(ex.map(one, lst))
    keep = [k for k, a in enumerate(got) if a is not None]
    log.info("일봉 %d/%d종목", len(keep), len(lst))
    X = np.stack([got[k] for k in keep], axis=1)
    codes = [lst[k]["code"] for k in keep]
    O, H, L, C, V = X
    # 거래정지 날은 시·고·저가가 0 으로 온다 → 종가로 채우고 거래량 0
    halt = ~(O > 0) & (C > 0)
    for a in (O, H, L):
        a[halt] = C[halt]
    V[halt] = 0
    ks_c = np.array([r[4] for r in ks], float)
    kq_c = np.array([kq.get(d, np.nan) for d in dates], float)
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache, dates=np.array(dates), codes=np.array(codes), O=O, H=H, L=L, C=C, V=V, ks=ks_c, kq=kq_c)
    return dates, codes, [O, H, L, C, V], ks_c, kq_c


def net_returns(entry, xp, xd, years) -> np.ndarray:
    tax = np.array([tax_rate(int(years[d])) for d in xd])
    side = D.COMMISSION + D.SLIPPAGE
    return xp * (1 - side - tax) / (entry * (1 + side)) - 1


def describe(r: np.ndarray) -> dict:
    if len(r) < 20:
        return {"n": int(len(r))}
    w, ls = r[r > 0], r[r <= 0]
    return {"n": int(len(r)), "avg": round(float(r.mean()) * 100, 2), "med": round(float(np.median(r)) * 100, 2),
            "win": round(float((r > 0).mean()) * 100, 1), "avg_win": round(float(w.mean()) * 100, 1) if len(w) else None,
            "avg_loss": round(float(ls.mean()) * 100, 1) if len(ls) else None,
            "t": round(float(r.mean() / (r.std(ddof=1) / len(r) ** 0.5)), 1)}


def slot_sim(ev_i, ev_t, rank, entry, xd, xp, state, C, dates, t0, slots=SLOTS):
    """돈을 slots 칸으로 나눠 신호가 나오면 다음 날 시가에 한 칸씩. 자리가 모자라면 거래대금 큰 순."""
    T = C.shape[1]
    by: dict[int, list[int]] = {}
    for j in np.where(state == 0)[0]:
        if ev_t[j] >= t0:
            by.setdefault(int(ev_t[j]) + 1, []).append(int(j))
    cash, pos, nav, n_tr = 1.0, [], [], 0
    side = D.COMMISSION + D.SLIPPAGE
    for d in range(t0, T):
        tot = cash + sum(u * C[ev_i[j], d - 1] for j, u in pos) if d else cash
        held = {int(ev_i[j]) for j, _ in pos}
        for j in sorted(by.get(d, []), key=lambda j: -rank[j]):
            if len(pos) >= slots:
                break
            if int(ev_i[j]) in held:
                continue
            amt = min(cash, tot / slots)
            if amt <= 0:
                break
            pos.append((j, amt / (entry[j] * (1 + side))))
            cash -= amt
            held.add(int(ev_i[j]))
            n_tr += 1
        keep = []
        for j, u in pos:
            if xd[j] == d:
                cash += u * xp[j] * (1 - side - tax_rate(int(dates[d][:4])))
            else:
                keep.append((j, u))
        pos = keep
        nav.append(cash + sum(u * C[ev_i[j], d] for j, u in pos))
    return np.array(nav), n_tr


def nav_stats(nav: np.ndarray, days: list[str]) -> dict:
    y = len(nav) / 246
    pk = np.maximum.accumulate(np.concatenate([[1.0], nav]))[1:]
    yr, last = {}, 1.0
    for d, v in zip(days, nav):
        yr.setdefault(d[:4], [last, v])
        yr[d[:4]][1] = v
        last = v
    return {"cagr": round((max(nav[-1], 1e-9) ** (1 / y) - 1) * 100, 1), "mdd": round(float((nav / pk - 1).min()) * 100, 1),
            "years": {k: round((b / a - 1) * 100, 1) for k, (a, b) in yr.items()}}


def run(out: Path, cache: Path | None = None, panel=None, start="2015-07", cut="2021-12") -> dict:
    dates, codes, (O, H, L, C, V), ks, kq = panel or load_panel(session(), cache=cache)
    years = [d[:4] for d in dates]
    t0 = next(i for i, d in enumerate(dates) if d >= start and i >= 40)
    f = D.features(O, H, L, C, V)
    sig = D.signals(O, H, L, C, V, f)
    # 비교 기준: 거래대금 50억 넘는 종목을 아무거나(시드 고정, 하루 5개)
    rng = np.random.default_rng(7)
    ctrl = np.zeros_like(sig["breakout"])
    with np.errstate(all="ignore"):
        liq = (f["tv"] >= 5e9) & (C >= 1000)
    for t in range(t0, C.shape[1]):
        c = np.where(liq[:, t])[0]
        if len(c):
            ctrl[rng.choice(c, min(5, len(c)), replace=False), t] = True
    res = {}
    for k, s in [*sig.items(), ("random", ctrl)]:
        ev_i, ev_t = np.nonzero(s[:, t0:])
        ev_t = ev_t + t0
        en, xd, xp, state = D.trades(ev_i, ev_t, O, H, L, C, V)
        ok = state == 0
        r = np.full(len(ev_i), np.nan)
        r[ok] = net_returns(en[ok], xp[ok], xd[ok], years)
        mth = np.array([dates[t][:7] for t in ev_t], dtype=str)
        a, b = ok & (mth <= cut), ok & (mth > cut)
        # 가정을 유리하게 바꿔 보기: 슬리피지 0원 / 신호 난 날 종가에 사서 다음 날 시가에 팔기
        tax = np.array([tax_rate(int(years[d])) for d in xd[ok]])
        free = xp[ok] * (1 - D.COMMISSION - tax) / (en[ok] * (1 + D.COMMISSION)) - 1
        nx = np.minimum(ev_t + 1, C.shape[1] - 1)
        go = (ev_t + 1 < C.shape[1]) & (V[ev_i, nx] > 0) & (f["chg"][ev_i, ev_t] < 0.29)      # 상한가에 묶인 종목은 종가에 살 수 없음
        ov = O[ev_i[go], nx[go]] / C[ev_i[go], ev_t[go]] - 1
        ovc = ov - np.array([2 * (D.COMMISSION + 0.001) + tax_rate(int(years[t])) for t in ev_t[go]])
        nav, n_tr = slot_sim(ev_i, ev_t, f["tv"][ev_i, ev_t], en, xd, xp, state, C, dates, t0)
        res[k] = {"name": D.SETUPS.get(k, {}).get("name", "아무 종목이나"), "desc": D.SETUPS.get(k, {}).get("desc", "거래대금 50억 넘는 종목 중 무작위(비교 기준)"),
                  "no_slip": round(float(free.mean()) * 100, 2) if len(free) else None,
                  "overnight": {"gross": round(float(ov.mean()) * 100, 2), "net": round(float(ovc.mean()) * 100, 2)} if len(ov) > 20 else None,
                  "all": describe(r[ok]), "design": describe(r[a]), "valid": describe(r[b]), "cant_buy": round(float((state == 1).mean()) * 100, 1) if len(state) else None,
                  "sim": {**nav_stats(nav, dates[t0:]), "trades": n_tr},
                  "nav": [round(float(x), 4) for x in _monthly(nav, dates[t0:])[1]]}
        log.info("%s: %s | 설계 %s | 검증 %s | 5칸 %s", res[k]["name"], res[k]["all"], res[k]["design"], res[k]["valid"],
                 {x: res[k]["sim"][x] for x in ("cagr", "mdd", "trades")})
    ms, _ = _monthly(np.ones(len(dates) - t0), dates[t0:])
    bench = {n: nav_stats(p[t0:] / p[t0 - 1], dates[t0:]) for n, p in (("코스피", ks), ("코스닥", kq))}
    result = {"generated_at": now_kst().strftime("%Y-%m-%d %H:%M KST"), "from": dates[t0], "to": dates[-1], "n_stocks": len(codes),
              "rules": {"stop": D.STOP * 100, "target": D.TARGET * 100, "days": D.DAYS, "slots": SLOTS,
                        "cost": round((2 * (D.COMMISSION + D.SLIPPAGE) + tax_rate(int(years[-1]))) * 100, 2)},
              "cut": cut, "months": ms, "setups": res, "bench": bench,
              "bench_nav": [round(float(x), 4) for x in _monthly(kq[t0:] / kq[t0 - 1], dates[t0:])[1]]}
    out.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return result


def _monthly(nav, days):
    last = {}
    for d, v in zip(days, nav):
        last[d[:7]] = v
    return list(last), list(last.values())


def main(argv=None) -> int:
    import logging
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "backtest_day.json"))
    ap.add_argument("--cache")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(Path(a.out), Path(a.cache) if a.cache else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
