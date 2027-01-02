"""미국 주식 '계속 갈아타기' 백테스트 → site/data/backtest_us.json

- 매달(또는 매주) 그 시점 시총 상위 600종목에서 사이트와 같은 함수(strategy.portfolio_weights)로 상위 8종목을 다시 고른다.
  사이트는 시총 100억 달러 이상(약 870종목)에서 고르지만, 과거 시총은 근사이고 사라진 회사가 많아 600종목까지만 본다.
  그중 상위 300종목(지금의 500억 달러 이상과 비슷한 수)이 점수의 기준이 되는 큰 회사, 나머지가 작은 회사(small)다.
- 재무(가치·퀄리티·성장)는 SEC 공시에서 '그날까지 접수된' 숫자만 쓴다(sec_us.py). 과거 시점 기록이 없는 애널리스트 추정치·목표가는 빠진다
  → 성장은 최근 분기 매출 전년비·두 분기 증가 속도 두 가지로만 잰다.
- 그 시점 시총 ≈ 수정주가 × 지금 주식 수(근사). 시장이 커진 만큼 기준도 움직이게, 300위 회사를 지금의 500억 달러로 놓고 크기를 잰다. 지금 시총이 작아진 회사도 넣으려고 상장사 목록을 넓게 받지만,
  인수·상장폐지된 회사는 빠져 있어 생존편향이 조금 남는다 → 같은 후보를 똑같이 나눠 산 '후보 평균'과 비교해야 공정하다.
- 신호는 그날 종가, 매매는 다음 거래일 종가. 달러 기준·배당 제외·세금 제외.
"""
from __future__ import annotations

import argparse
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import numpy as np

from . import sec_us, strategy, us
from .backtest import collapse_offsets, split_stats, stats, value_study
from .util import log, now_kst, session

ROOT = Path(__file__).resolve().parents[1]
BIG = ["NVDA", "AAPL", "GOOGL", "META", "TSLA", "AMZN", "MSFT"]
POOL, LARGE, MA = 600, 300, 200                              # LARGE: 큰 회사로 보는 순위
SHARED = ("before", "big", "nosize", "ma")        # config 의 국내 변형 중 미국에도 똑같이 돌려 보는 것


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


class Pool:
    """t일 종가 기준 시총 상위 n종목과 점수 재료(그날까지 알 수 있던 것만)."""

    def __init__(self, P, shares, codes, names, sectors, fin, fx, dates, ma, ma60, big_usd):
        self.__dict__.update(P=P, shares=shares, codes=codes, names=names, sectors=sectors, fin=fin, fx=fx, dates=dates, ma=ma, ma60=ma60, big_usd=big_usd)
        self.memo, self.fmemo, self.actual = {}, {}, us.ACTUAL

    def other(self, actual):
        """같은 자료로 성장 계산식만 바꾼 후보(계산식에 얼마나 민감한지 보려고)"""
        p = copy.copy(self)
        p.memo, p.actual = {}, actual
        return p

    def top(self, t: int, n: int) -> list[int]:
        old = ~np.isnan(self.P[:, t - 251]) & ~np.isnan(self.P[:, t])
        mc = np.where(old, self.P[:, t] * self.shares, -1.0)
        return [int(i) for i in np.argsort(-mc)[:n] if mc[i] > 0]

    def fund(self, i: int, t: int) -> dict:
        if (i, t) not in self.fmemo:
            c, day, d = self.codes[i], self.dates[t], self.fin.get(self.codes[i])
            sec = self.sectors[c]
            usd = self.fx.to_usd(d.get("cur"), day) if d else None
            px = float(self.P[i, t])
            r = sec_us.ratios(d, day, px * float(self.shares[i]), usd, sec == "금융", px)
            r.update(sec_us.growth_asof(d, day))
            self.fmemo[i, t] = r
        return self.fmemo[i, t]

    def at(self, t: int, n: int = POOL) -> list[dict]:
        if (t, n) not in self.memo:
            P, out, top = self.P, [], self.top(t, n)
            cap = [float(P[i, t] * self.shares[i]) for i in top]
            for k, i in enumerate(top):
                f, c = self.fund(i, t), self.codes[i]
                roe = f["ep"] / f["bp"] * 100 if f["ep"] is not None and (f["bp"] or 0) > 0 else None
                out.append({"code": c, "name": self.names[c], "group": c, "sector": self.sectors[c], "mcap_eok": 1e9, "small": k >= LARGE, **f, "roe": roe,
                            "mcap_usd": cap[k] / cap[min(LARGE, len(cap)) - 1] * self.big_usd,
                            "is_financial": self.sectors[c] == "금융", "mom": P[i, t - 20] / P[i, t - 251] - 1, "ret_3m": (P[i, t] / P[i, t - 62] - 1) * 100,
                            "vol_annual": float(np.std(np.diff(np.log(P[i, t - 250:t + 1])))) * 252 ** 0.5 * 100,
                            "trend_break": bool(P[i, t] < self.ma[i, t]), "gap200": float(P[i, t] / self.ma[i, t] - 1) * 100, "turned": bool(P[i, t] > self.ma60[i, t]),
                            "score": {"grade": "white", "total": 0, "quality_fails": []}})
            us.add_growth_and_quality(out, forward=(), actual=self.actual)
            self.memo[t, n] = out
        return [dict(x) for x in self.memo[t, n]]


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


def with_set(cfg: dict, sets: dict) -> dict:
    c = copy.deepcopy(cfg)
    for path, val in sets.items():
        node, ks = c, path.split(".")
        for k in ks[:-1]:
            node = node[k]
        node[ks[-1]] = val
    return c


def run(cfg: dict, out: Path, data=None, fin=None, fx=None) -> dict:
    bt = cfg["backtest"]
    got, spx = data or load(bt["start"])
    dates, codes, names, P, shares, bad = matrix(got, spx)
    sectors = {u["code"]: us.broad_sector(u.get("sector")) for u, _ in got}
    I = np.array([r[4] for r in spx], float)
    log.info("미국 백테스트: %d종목 · %s~%s · 제외 %s", len(codes), dates[0], dates[-1], bad[:20])
    cs = np.nancumsum(np.nan_to_num(P), axis=1)

    def mean_of(n):
        m = np.full_like(P, np.nan)
        m[:, n:] = (cs[:, n:] - cs[:, :-n]) / n
        return m
    ma = mean_of(MA)
    mdays, wdays = signal_days(dates, "M"), signal_days(dates, "W")
    t0 = next(d for d in mdays if d >= 252 and dates[d] >= "2017-04")     # 국내 백테스트와 같은 시작
    rf = bt.get("cash_yield_pct", 2.5) / 100
    rf_d, rf_m = (1 + rf) ** (1 / 252) - 1, (1 + rf) ** (1 / 12) - 1
    cost, cut = 0.0015, bt.get("split", "2021-12")
    eq = 1 - (cfg["cash"].get("fixed_pct") or 20) / 100
    after = [d for d in mdays if d >= t0]

    pool = Pool(P, shares, codes, names, sectors, fin, fx, dates, ma, mean_of(60), cfg["overseas"]["big_mcap_busd"] * 1e9)
    if fin is None:      # 한 번이라도 상위 600위에 든 회사의 공시를 받는다(일주일 안에 받은 것은 그대로)
        need = sorted({codes[i] for d in {*after, *(d for d in wdays if d >= t0)} for i in pool.top(d, POOL)})
        sec_us.refresh(need, now_kst(), max_age=6)
        pool.fin = {c: sec_us.load(c) for c in need}
    if fx is None:
        pool.fx = sec_us.FX(session(), days=(date.today() - date.fromisoformat(bt["start"])).days + 30)
    cover = [sum(x["ep"] is not None for x in L) / len(L) for L in (pool.at(d) for d in after)]
    log.info("  재무가 있는 후보: 평균 %.0f%% (처음 %.0f%% · 끝 %.0f%%)", sum(cover) / len(cover) * 100, cover[0] * 100, cover[-1] * 100)

    base_cfg = us.config_for(cfg)
    sel_ = base_cfg["strategy"]["selection"]

    def chooser(sets=None, once=False, pl=pool):
        c, state = with_set(base_cfg, sets or {}), {"val": set()}

        def f(t, prev):
            if once and prev:
                return None
            have = pl.at(t)
            port = strategy.portfolio_weights(have, 0, c, prev=prev, prev_value=state["val"] & prev)
            state["val"] = set(port["value"])
            return {x["code"]: x["weight_pct"] / 100 for x in have if x["weight_pct"] > 0}
        return f

    def even(t, prev):
        L = pool.top(t, POOL)
        return {codes[i]: 1 / len(L) for i in L}
    S = "strategy.selection."
    spec = [("now", "지금 방식", "매달 말 점수 상위 8종목. 작은 회사만 점수를 깎음. AI 점수는 과거에 없어 모두 가운데 값(50점)으로 둠", mdays, lambda: chooser(), eq),
            ("gate40", "비싸면 깎음", "지금 방식에 더해 가치가 40점에서 모자란 만큼 점수를 깎음. 미국에서는 크게 오른 종목 대부분이 늘 비싸 보인다", mdays,
             lambda: chooser({S + "minus.value": {"need": 40, "per": 1, "max": 40}}), eq),
            ("weekly", "매주 교체", "지금 방식을 매주 적용", wdays, lambda: chooser(), eq),
            ("trend", "추세만(재무 없이)", "성장·가치·퀄리티를 빼고 추세 25 : 안정성 5 로만 고름", mdays,
             lambda: chooser({S + "weights": {"quality": 0, "value": 0, "growth": 0, "flow": 30}}), eq),
            ("hold", "안 바꾸고 보유", "2017년 봄에 고른 8종목을 끝까지 보유", mdays, lambda: chooser(once=True), eq),
            ("pool", f"후보 {POOL}종목 똑같이", f"고르지 않고 그 시점 시총 상위 {POOL}종목을 같은 비중으로(비교 기준)", mdays, lambda: even, 1.0)]
    for v in bt.get("variants") or []:
        if v["id"] in SHARED:      # 직전 방식도 미국에서는 가치로 깎지 않았고, 크기는 달러 기준으로 쟀다
            sets = {k: {**x, "size": sel_["minus"]["size"], "value": None} if k == S + "minus" else x for k, x in v["set"].items()}
            spec.append((v["id"], v["name"], v.get("desc", "").replace("비싼 종목, ", ""), mdays, lambda sets=sets: chooser(sets), eq))
    for vid, nm, keys in (("g_accel", "성장 계산: 계절 영향 뺌", ("q_rev_g", "accel")), ("g_yoy", "성장 계산: 1년 전 비교만", ("q_rev_g",))):
        spec.append((vid, nm, "지금 방식에서 분기 매출로 성장을 재는 식만 바꿈 — 결과가 계산식에 얼마나 민감한지 보려는 것", mdays, lambda keys=keys: chooser(pl=pool.other(keys)), eq))
    for vid, nm, n in (("quarterly", "분기마다 교체", 3), ("yearly", "1년마다 교체", 12)):
        for k in range(n):
            spec.append((f"{vid}#{k}", nm, f"지금 방식을 {n}개월마다만(시작 달 {n}가지의 가운데 값)",
                         [t0] + [d for j, d in enumerate(after) if j and j % n == k], lambda: chooser(), eq))
    bm, bnav, br = monthly(I[t0:] / I[t0], dates, t0)
    V = {}
    for vid, nm, desc, days, ch, e in spec:
        nav, to, holds = simulate(days, ch(), P, codes, t0, e, cost, rf_d)
        ms, vals, r = monthly(nav, dates, t0)
        yr = {}
        for d, h in holds.items():
            yr[dates[d][:4]] = [names[c] for c in list(h)[:4]]
        V[vid] = {"name": nm, "desc": desc, "months": ms, "nav": [round(x, 4) for x in vals], "stats": stats(vals, r, rf_m, br),
                  "split": split_stats(ms, r, br, rf_m, cut), "turnover_ann": round(to * 100),
                  "avg_hold": round(float(np.mean([len(h) for h in holds.values()])), 1), "mdd_daily": round(mdd_info(nav)[0] * 100, 1),
                  "holds": yr if vid in ("ours", "now") else None}
        log.info("  %s: %s", nm, V[vid]["stats"])
    V = collapse_offsets(V)
    # '안 바꾸고 보유'는 시작한 날의 운이 전부다 → 첫 2년의 각 달에 시작해, 같은 기간 갈아타기와 비교
    base = simulate(mdays, chooser(), P, codes, t0, eq, cost, rf_d)[0]
    sweep = []
    for s0 in after[:24]:
        h = simulate(mdays, chooser(once=True), P, codes, s0, eq, cost, rf_d)[0]
        y = (len(h) - 1) / 252
        sweep.append((h[-1] ** (1 / y) - 1, (base[-1] / base[s0 - t0]) ** (1 / y) - 1))
    hs = sorted(x[0] for x in sweep)
    V["hold"].update(range=[round(hs[0] * 100, 1), round(hs[-1] * 100, 1)], median=round(hs[len(hs) // 2] * 100, 1),
                     beat=[int(sum(a > b for a, b in sweep)), len(sweep)])
    log.info("  보유 시작 달 24가지: %s", V["hold"]["range"] + [V["hold"]["median"]] + V["hold"]["beat"])
    # 200일선 아래 가치주 묶음 비교: 매달 큰 회사(상위 300종목)
    ix = {d: k for k, d in enumerate(after)}

    def fwd(k, c, h):
        if k + h >= len(after):
            return None
        i = pos[c]
        a_, b_ = P[i, after[k]], P[i, after[k + h]]
        return float(b_ / a_ - 1) if a_ == a_ and b_ == b_ else None
    pos = {c: k for k, c in enumerate(codes)}
    study = value_study([pool.at(d)[:LARGE] for d in ix], sel_, fwd)
    for g in study["groups"]:
        log.info("  묶음 %s n=%d %s", g["name"], g["n"], {h: (x["ex"], x["t"], x["win"]) for h, x in g["h"].items()})
    res = {"generated_at": now_kst().strftime("%Y-%m-%d %H:%M KST"), "version": sel_.get("version"), "n_stocks": len(codes), "excluded": bad, "variants": V, "study": study,
           "coverage_pct": round(sum(cover) / len(cover) * 100, 1),
           "benchmark": {"name": "S&P500(가격지수)", "months": bm, "nav": [round(x, 4) for x in bnav], "stats": stats(bnav, br, rf_m),
                         "split": split_stats(bm, br, br, rf_m, cut)},
           "big": big_names(P, codes, names, ma, dates, t0, mdays, cost, rf_d),
           "warnings": ["재무는 SEC 공시에서 그날까지 접수된 숫자만 썼고, 과거 기록이 없는 애널리스트 추정치는 빠졌습니다. 인수되거나 상장폐지된 회사가 없어 실제보다 좋게 나올 수 있으니, "
                        f"S&P500보다 '후보 {POOL}종목 똑같이'와 비교하는 쪽이 공정합니다."],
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
