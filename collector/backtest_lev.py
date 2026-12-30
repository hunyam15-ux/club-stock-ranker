"""고수익형 후보 검증: 나스닥100 1·2·3배를 1986년부터 → site/data/backtest_lev.json

- 자료: FRED NASDAQ100(가격지수, 배당 제외)·DTB3(미국 3개월 국채)·DEXKOUS(원/달러). 2000년 닷컴 붕괴와 2008년이 모두 들어간다.
- 레버리지는 '하루 수익률의 N배'를 매일 이어 붙이고 보수 연 0.95%와 빌린 돈의 이자(국채금리+0.4%p)를 뺀다.
  실제 ETF(QLD·TQQQ, 2010~)와 비교해 오차를 함께 적는다.
- 200일 규칙: 지수가 200일 평균 위면 보유, 아래면 전부 현금(국채금리). 확인은 매달 말, 매매는 다음 거래일 종가.
  종목 쪽 변곡점 규칙과 같은 값이며, 결과를 보고 고르지 않았다. 확인 주기를 매주·매일로 바꾼 결과를 폭으로 함께 낸다.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from . import macro, market, us
from .util import log, now_kst, session

ROOT = Path(__file__).resolve().parents[1]
FEE, SPREAD, SWITCH, MA = 0.0095, 0.004, 0.001, 200
SPECS = [("ndx1", "나스닥100 보유", 1, False), ("ndx1r", "나스닥100 + 200일 규칙", 1, True), ("ndx2", "나스닥100 2배 보유", 2, False),
         ("ndx2r", "나스닥100 2배 + 200일 규칙", 2, True), ("ndx3", "나스닥100 3배 보유", 3, False), ("ndx3r", "나스닥100 3배 + 200일 규칙", 3, True)]


def align(dates: list[str], rows: list[tuple[str, float]]) -> np.ndarray:
    """날짜에 맞춰 직전 값으로 채운다"""
    out, j, last = np.full(len(dates), np.nan), 0, np.nan
    for i, d in enumerate(dates):
        while j < len(rows) and rows[j][0] <= d:
            last = rows[j][1]
            j += 1
        out[i] = last
    return out


def sma(p: np.ndarray, n: int) -> np.ndarray:
    cs = np.concatenate([[0.0], np.cumsum(p)])
    out = np.full(len(p), np.nan)
    out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def checks(dates: list[str], freq: str) -> np.ndarray:
    """그날 종가로 신호를 확인하는 날"""
    if freq == "D":
        return np.ones(len(dates), bool)
    key = (lambda d: d[:7]) if freq == "M" else (lambda d: "%d-%02d" % datetime.fromisoformat(d).isocalendar()[:2])
    k = [key(d) for d in dates]
    return np.array([i + 1 < len(k) and k[i] != k[i + 1] for i in range(len(k))])


def hold_mask(p: np.ndarray, dates: list[str], freq: str) -> np.ndarray:
    """h[t]=True 면 t-1 종가 → t 종가 구간을 들고 있다. 신호(t일 종가) → 다음 날 종가 체결 → 그다음 날부터 반영"""
    ma, ck = sma(p, MA), checks(dates, freq)
    on, cur = np.zeros(len(p), bool), False
    want = np.zeros(len(p), bool)
    for t in range(len(p)):
        if ck[t] and not np.isnan(ma[t]):
            cur = p[t] >= ma[t]
        want[t] = cur
    on[2:] = want[:-2]
    return on


def simulate(p, rf, lev: int, on: np.ndarray, fx: np.ndarray | None = None, fee: float | None = None) -> np.ndarray:
    """매일 순자산(1에서 시작). p=지수, rf=연 금리(소수), on=보유 여부"""
    r = np.concatenate([[0.0], p[1:] / p[:-1] - 1])
    rfd = np.concatenate([[0.0], rf[:-1]]) / 252
    f = (FEE if lev > 1 else 0.002) if fee is None else fee
    lr = lev * r - (lev - 1) * (rfd + SPREAD / 252) - f / 252
    if fx is not None:
        lr = (1 + lr) * np.concatenate([[1.0], fx[1:] / fx[:-1]]) - 1
    day = np.where(on, lr, rfd)
    sw = np.concatenate([[False], on[1:] != on[:-1]])
    day = (1 + np.maximum(day, -1)) * np.where(sw, 1 - SWITCH, 1.0) - 1
    day[0] = 0
    return np.cumprod(1 + day)


def summarize(nav: np.ndarray, dates: list[str], windows=(3, 5, 10)) -> dict:
    y = (len(nav) - 1) / 252
    pk = np.maximum.accumulate(nav)
    dd = nav / pk - 1
    lo = int(np.argmin(dd))
    under, best = 0, 0
    for v in dd:
        under = under + 1 if v < 0 else 0
        best = max(best, under)
    yrs, prev = {}, nav[0]
    for i, d in enumerate(dates):
        if i + 1 == len(dates) or dates[i + 1][:4] != d[:4]:
            yrs[d[:4]] = round((nav[i] / prev - 1) * 100, 1)
            prev = nav[i]
    roll = {}
    for w in windows:
        n = 252 * w
        if len(nav) > n + 252:
            x = (nav[n:] / nav[:-n]) ** (1 / w) - 1
            roll[str(w)] = {"min": round(float(x.min()) * 100, 1), "med": round(float(np.median(x)) * 100, 1), "max": round(float(x.max()) * 100, 1),
                            "loss": round(float((x < 0).mean()) * 100, 0)}
    return {"cagr": round((nav[-1] / nav[0]) ** (1 / y) * 100 - 100, 1), "mdd": round(float(dd.min()) * 100, 1), "mdd_at": dates[lo][:7],
            "under_years": round(best / 252, 1), "worst_year": min(yrs.items(), key=lambda x: x[1]), "roll": roll, "years": yrs}


def monthly(nav, dates):
    last = {}
    for d, v in zip(dates, nav):
        last[d[:7]] = float(v)
    return list(last), [round(v, 4) for v in last.values()]


def current(rows: list[tuple[str, float]]) -> dict:
    """200일 규칙의 지금 상태. hold = 지난달 마지막 거래일에 확인한 결과(이번 달 내내 유지)"""
    dates, p = [d for d, _ in rows], np.array([v for _, v in rows], float)
    ma = sma(p, MA)
    j = int(np.where(checks(dates, "M") & ~np.isnan(ma))[0][-1])
    return {"date": dates[-1], "close": round(float(p[-1]), 2), "ma200": round(float(ma[-1]), 2), "gap_pct": round(float(p[-1] / ma[-1] - 1) * 100, 1),
            "above": bool(p[-1] >= ma[-1]), "checked": dates[j], "hold": bool(p[j] >= ma[j]), "from_high_pct": round(float(p[-1] / p[-250:].max() - 1) * 100, 1)}


MIX = {"ndx2r": 0.7, "stocks": 0.3}        # 고수익형: 40년 검증이 있는 쪽을 크게, 지수를 못 이긴 종목 선정은 30%까지


def mixes(lev: dict, site_data: Path) -> dict | None:
    """국내·미국 종목 백테스트(월별)와 섞는다. 종목 몫 = 두 백테스트에서 채권·현금 20%를 뺀 순수 종목 수익을 반반"""
    try:
        kr, uu = ((v.get("now") or v["cycle"]) for v in (json.loads((site_data / f).read_text(encoding="utf-8"))["variants"]
                                                          for f in ("backtest.json", "backtest_us.json")))
    except Exception as e:  # noqa: BLE001
        log.warning("종목 백테스트 없음: %s", e)
        return None
    rf = 1.025 ** (1 / 12) - 1

    def rets(m, n, first=None):
        out, prev = {}, first
        for a, b in zip(m, n):
            if prev:
                out[a] = b / prev - 1
            prev = b
        return out
    pure = [{m: (r - 0.2 * rf) / 0.8 for m, r in rets(v["months"], v["nav"], 1.0).items()} for v in (kr, uu)]
    nd = {k: rets(lev[k]["months"], lev[k]["nav"]) for k in ("ndx1", "ndx2r")}
    ms = [m for m in kr["months"] if m in pure[1] and m in nd["ndx2r"]]
    out = {}
    for k, nm, g in (("base", "기본형(종목 80 + 채권·현금 20)", lambda m: 0.4 * pure[0][m] + 0.4 * pure[1][m] + 0.2 * rf),
                     ("aggr", "고수익형", lambda m: MIX["ndx2r"] * nd["ndx2r"][m] + MIX["stocks"] * (pure[0][m] + pure[1][m]) / 2),
                     ("ndx1", "나스닥100만 보유", lambda m: nd["ndx1"][m])):
        v, pk, dd, nav, yr = 1.0, 1.0, 0.0, [], {}
        for m in ms:
            x = g(m)
            v *= 1 + x
            pk = max(pk, v)
            dd = min(dd, v / pk - 1)
            nav.append(round(v, 4))
            yr[m[:4]] = yr.get(m[:4], 1.0) * (1 + x)
        w = min(yr, key=yr.get)
        out[k] = {"name": nm, "nav": nav, "cagr": round((v ** (12 / len(ms)) - 1) * 100, 1), "mdd": round(dd * 100, 1),
                  "worst_year": [w, round((yr[w] - 1) * 100, 1)], "years": {y: round((x - 1) * 100, 1) for y, x in yr.items()}}
        log.info("섞은 결과 %s: %s", nm, {x: out[k][x] for x in ("cagr", "mdd", "worst_year")})
    return {"months": ms, "weights": MIX, **out}


def run(out: Path | None, data=None) -> dict:
    if data is None:
        s = session()
        data = {k: macro.fetch_series(s, sid, days=20000) for k, sid in (("ndx", "NASDAQ100"), ("rf", "DTB3"), ("fx", "DEXKOUS"))}
        for k, rc in (("QLD", "QLD"), ("TQQQ", "TQQQ.O")):
            try:
                data[k] = [(r[0], r[4]) for r in us.fetch_daily(rc, 7000)]
            except Exception as e:  # noqa: BLE001
                log.warning("%s: %s", k, e)
        try:
            data["kospi"] = [(r[0], r[4]) for r in market.fetch_daily(s, "KOSPI", 3000)]
            data["klev"] = [(r[0], r[4]) for r in market.fetch_daily(s, "122630", 3000)]
        except Exception as e:  # noqa: BLE001
            log.warning("코스피 레버리지: %s", e)
    dates = [d for d, _ in data["ndx"]]
    p = np.array([v for _, v in data["ndx"]], float)
    rf, fx = align(dates, data["rf"]) / 100, align(dates, data["fx"])
    t0 = MA + 25
    D0 = dates[t0:]
    res = {}
    for vid, nm, lev, rule in SPECS:
        on = hold_mask(p, dates, "M") if rule else np.ones(len(p), bool)
        nav = simulate(p, rf, lev, on)[t0:]
        nav = nav / nav[0]
        krw = simulate(p, rf, lev, on, fx)[t0:]
        d = {"name": nm, "lev": lev, "rule": rule, "usd": summarize(nav, D0), "krw": {k: v for k, v in summarize(krw / krw[0], D0).items() if k != "years"}}
        for a, b, lab in (("1986", "1999", "1986~1999"), ("2000", "2009", "2000~2009"), ("2010", "2026", "2010~")):
            i = [k for k, x in enumerate(D0) if a <= x[:4] <= b]
            if len(i) > 300:
                z = summarize(nav[i[0]:i[-1] + 1], D0[i[0]:i[-1] + 1], ())
                d.setdefault("eras", {})[lab] = {"cagr": z["cagr"], "mdd": z["mdd"]}
        if rule:
            rng = [summarize((lambda n: n / n[0])(simulate(p, rf, lev, hold_mask(p, dates, q))[t0:]), D0, ()) for q in ("W", "D")]
            d["freq"] = {q: {"cagr": z["cagr"], "mdd": z["mdd"]} for q, z in zip(("매주", "매일"), rng)}
            d["switches_per_year"] = round(float((on[1:] != on[:-1])[t0:].sum()) / ((len(p) - t0) / 252), 1)
            d["in_market"] = round(float(on[t0:].mean()) * 100)
        d["months"], d["nav"] = monthly(nav, D0)
        res[vid] = d
        log.info("%s: USD %s | KRW %s | 시대별 %s | 주기 %s", nm, {k: d["usd"][k] for k in ("cagr", "mdd", "mdd_at", "under_years", "worst_year", "roll")},
                 {k: d["krw"][k] for k in ("cagr", "mdd")}, d.get("eras"), d.get("freq"))
    check = {}
    for k, lev in (("QLD", 2), ("TQQQ", 3)):
        if data.get(k):
            a0 = data[k][0][0]
            i = next(j for j, d in enumerate(dates) if d >= a0)
            sim = simulate(p[i:], rf[i:], lev, np.ones(len(p) - i, bool))
            act = align(dates[i:], data[k])
            y = (len(sim) - 1) / 252
            check[k] = {"from": dates[i], "sim": round((sim[-1] ** (1 / y) - 1) * 100, 1), "actual": round(((act[-1] / act[0]) ** (1 / y) - 1) * 100, 1)}
    log.info("실제 ETF 와 비교: %s", check)
    kor = None
    if data.get("klev"):
        kd = [d for d, _ in data["kospi"]]
        kp, kl = np.array([v for _, v in data["kospi"]], float), align([d for d, _ in data["kospi"]], data["klev"])
        on = hold_mask(kp, kd, "M")
        kr = np.concatenate([[0.0], kl[1:] / kl[:-1] - 1])
        sw = np.concatenate([[False], on[1:] != on[:-1]])
        rule = np.cumprod((1 + np.where(on, kr, 0.025 / 252)) * np.where(sw, 1 - SWITCH, 1.0))[t0:]
        kor = {"from": kd[t0], "index": summarize(kp[t0:] / kp[t0], kd[t0:], (3,)), "lev2": summarize(kl[t0:] / kl[t0], kd[t0:], (3,)),
               "lev2r": summarize(rule / rule[0], kd[t0:], (3,))}
        log.info("코스피200 2배: %s", {k: ({x: v[x] for x in ("cagr", "mdd", "worst_year")} if isinstance(v, dict) else v) for k, v in kor.items()})
    mix = mixes(res, out.parent if out else ROOT / "site" / "data")
    result = {"generated_at": now_kst().strftime("%Y-%m-%d %H:%M KST"), "from": D0[0], "to": D0[-1], "variants": res, "check": check, "kospi": kor, "mix": mix,
              "fee": FEE * 100}
    if out:
        out.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return result


def main(argv=None) -> int:
    import logging
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "backtest_lev.json"))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(Path(a.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
