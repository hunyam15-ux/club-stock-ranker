"""임시 실험: 연 40% 방식이 있는지, 있다면 뒤 기간에도 통하는지"""
import itertools, json, logging, math, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CD = Path(".cache/px"); CD.mkdir(parents=True, exist_ok=True)
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
T00 = time.time()
DROP = {"KDP"}                  # 2018년 특별배당(주당 103.75달러) 때문에 가격만 보면 -85%로 보인다
DAYS, ROWS = 4500, 3000          # 미국은 달력 날짜 수, 국내는 거래일 수


def say(*a):
    print(f"[{time.time() - T00:6.0f}s]", *a, flush=True)


# ------------------------------------------------------------------ 자료
def build_us(name="us", pages=12, minb=3.0):
    from collector import us
    f = CD / f"{name}.npz"
    if f.exists():
        return
    uni = us.pick_universe(us.fetch_listing(pages), minb)
    say("미국 상장", len(uni))

    def one(u):
        for _ in range(3):
            try:
                return u, us.fetch_daily(u["rcode"], DAYS)
            except Exception:  # noqa: BLE001
                time.sleep(1)
        return u, None
    with ThreadPoolExecutor(12) as ex:
        got = []
        for k, x in enumerate(ex.map(one, uni)):
            got.append(x)
            if k % 200 == 0:
                say("  받는 중", k, len(x[1] or []))
    spx = us.fetch_daily(".INX", DAYS, index=True)
    save(f, got, spx, lambda u: (u["code"], u["name"], us.broad_sector(u.get("sector")), (u["mcap_usd"] or 0) / u["price"]))


def build_kr():
    from collector import market, universe
    from collector.util import session
    f = CD / "kr.npz"
    if f.exists():
        return
    s = session()
    cfg = yaml.safe_load(open("config/settings.yaml"))["universe"]
    L = [x for x in universe.fetch_listing(s) if not universe.is_excluded(x, {**cfg, "min_trade_value_mil": 0, "min_mcap_eok": 500})]
    try:
        ind = universe.fetch_industries(s)
    except Exception:  # noqa: BLE001
        ind = {}
    say("국내 상장", len(L))

    def one(u):
        for _ in range(3):
            try:
                return u, market.fetch_daily(session(), u["code"], ROWS)
            except Exception:  # noqa: BLE001
                time.sleep(1)
        return u, None
    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(one, L))
    ks = market.fetch_daily(s, "KOSPI", ROWS)
    save(f, got, ks, lambda u: (u["code"], u["name"], ind.get(u["code"], "미분류"), (u["mcap_eok"] or 0) * 1e8 / u["price"]))


def save(f, got, idx, meta):
    dates = [r[0] for r in idx]
    ix = {d: i for i, d in enumerate(dates)}
    M, A = [], []
    for u, dd in got:
        if not dd or len(dd) < 130:
            continue
        a = np.full((5, len(dates)), np.nan, np.float32)
        for r in dd:
            i = ix.get(r[0])
            if i is not None:
                a[:, i] = [r[1] or np.nan, r[2] or np.nan, r[3] or np.nan, r[4], r[5] if r[5] is not None else np.nan]
        M.append(meta(u)); A.append(a)
    np.savez_compressed(f, dates=np.array(dates), index=np.array([r[4] for r in idx], float), meta=np.array([[str(x) for x in m] for m in M]), px=np.stack(A, 1))
    say(f, len(M), "종목", len(dates), "일", f.stat().st_size // 1024 // 1024, "MB")


def build_macro():
    from collector import macro
    from collector.util import session
    f = CD / "macro.json"
    if f.exists():
        return
    s = session()
    f.write_text(json.dumps({k: macro.fetch_series(s, sid, days=20000) for k, sid in (("ndx", "NASDAQ100"), ("rf", "DTB3"), ("fx", "DEXKOUS"))}))


class Mkt:
    def __init__(self, name, start):
        z = np.load(CD / f"{name}.npz")
        self.name, self.dates, self.I = name, [str(d) for d in z["dates"]], z["index"]
        m = z["meta"]
        self.codes, self.names, self.sec, self.shares = [str(x) for x in m[:, 0]], [str(x) for x in m[:, 1]], [str(x) for x in m[:, 2]], m[:, 3].astype(float)
        O, H, L, C, V = z["px"].astype(np.float64)
        bad, fixed, jumps = [], [], []
        FIX = name == "us_all"
        for i in range(len(C)):       # 빈 날은 직전 값(시작 전은 그대로 비움)
            ok = np.where(~np.isnan(C[i]))[0]
            a = C[i]
            j = ok[0]
            s = pd.Series(a[j:]).ffill().to_numpy()
            C[i, j:] = s
            r = s[1:] / s[:-1]
            j0 = np.where((r > 3.5) | (r < 0.25))[0]
            if len(j0) and FIX and len(j0) <= 12:      # 주식 병합·분할이 반영되지 않은 자료로 보고 그날 앞의 값을 이어 붙인다(그날 수익률은 0으로 — 진짜 급등이었다면 손해 보는 쪽)
                for q in j0:
                    C[i, j:j + q + 1] *= r[q]; O[i, j:j + q + 1] *= r[q]; H[i, j:j + q + 1] *= r[q]; L[i, j:j + q + 1] *= r[q]; V[i, j:j + q + 1] /= r[q]
                fixed.append(i)
            elif len(j0) and name in ("us_y", "us_ylong"):
                jumps.append((i, [(self.dates[j + q + 1], round(float(r[q]), 2)) for q in j0]))
                if self.codes[i] in DROP:
                    bad.append(i)
            elif len(j0):
                bad.append(i)
        self.jumps = {self.codes[i]: x for i, x in jumps}
        self.bad = [self.codes[i] for i in bad]; self.fixed = [self.codes[i] for i in fixed]
        keep = np.array([i for i in range(len(C)) if i not in set(bad)])
        self.O, self.H, self.L, self.P, self.V = O[keep], H[keep], L[keep], C[keep], np.nan_to_num(V[keep])
        self.codes, self.names, self.sec, self.shares = [self.codes[i] for i in keep], [self.names[i] for i in keep], [self.sec[i] for i in keep], self.shares[keep]
        self.start = start
        d = self.dates
        t0 = next(i for i, x in enumerate(d) if x >= start)
        self.M = [i for i in range(t0, len(d) - 1) if d[i][:7] != d[i + 1][:7]]
        wk = lambda x: date.fromisoformat(x).isocalendar()[:2]
        self.W = [i for i in range(self.M[0], len(d) - 1) if wk(d[i]) != wk(d[i + 1])]
        cs = np.nancumsum(np.nan_to_num(self.P), 1)
        self.cs = cs
        dv = np.nan_to_num(self.P * self.V)
        self.dcs = np.cumsum(dv, 1)
        ci = np.cumsum(self.I)
        self.ima = np.full(len(self.I), np.nan); self.ima[200:] = (ci[200:] - ci[:-200]) / 200

    def ma(self, n, t):
        return (self.cs[:, t] - self.cs[:, t - n]) / n

    def pool(self, t, kind, n):
        P = self.P
        ok = ~np.isnan(P[:, t - 251]) & ~np.isnan(P[:, t])
        x = P[:, t] * self.shares if kind == "mc" else (self.dcs[:, t] - self.dcs[:, t - 60])
        x = np.where(ok, x, -1.0)
        return np.argsort(-x)[:n]


def pct(x):
    """후보 안 백분위(0~100). 빈 값은 30"""
    r = pd.Series(x).rank(pct=True).to_numpy() * 100
    return np.where(np.isnan(x), 30.0, r)


def price_feats(m, t):
    P = m.P
    with np.errstate(all="ignore"):
        g = lambda a, b: P[:, t - a] / P[:, t - b] - 1
        lr = np.diff(np.log(P[:, t - 250:t + 1]), axis=1)
        vol = np.nanstd(lr, 1) * 252 ** 0.5
        hi = np.nanmax(P[:, t - 251:t + 1], 1)
        w = P[:, t - 250:t + 1]
        ir = m.I[t - 249:t + 1] / m.I[t - 250:t] - 1
        r = w[:, 1:] / w[:, :-1] - 1
        r0 = r - r.mean(1, keepdims=True); i0 = ir - ir.mean()
        beta = (r0 * i0).mean(1) / (i0 ** 2).mean()
        y = np.log(P[:, t - 89:t + 1]); x = np.arange(90) - 44.5
        sl = ((y - y.mean(1, keepdims=True)) * x).sum(1) / (x ** 2).sum()
        r2 = (sl[:, None] * x) .var(1) / y.var(1)
        V = m.V[:, t - 250:t + 1]; dv = V * w
        r20, v20 = np.log(P[:, t - 59:t + 1] / P[:, t - 60:t]), np.log(V[:, -60:] + 1)
        z = lambda a_: (a_ - a_.mean(1, keepdims=True)) / (a_.std(1, keepdims=True) + 1e-12)
        d14 = np.diff(P[:, t - 14:t + 1], axis=1); up = np.maximum(d14, 0).sum(1)
        O = m.O[:, t - 250:t + 1]
        ov = np.nansum(np.log(O[:, 1:] / w[:, :-1])[:, -126:], 1); it = np.nansum(np.log(w / O)[:, -126:], 1)
        ext = {"beta": beta, "clenow": (np.exp(sl * 250) - 1) * r2, "resid": g(20, 251) - beta * (m.I[t - 20] / m.I[t - 251] - 1), "accel": g(0, 62) - g(0, 251) / 4,
               "illiq": np.log((np.abs(r) / np.maximum(dv[:, 1:], 1)).mean(1)), "skew": (r0 ** 3).mean(1) / (r0.std(1) ** 3 + 1e-12), "max5": np.sort(r[:, -21:], 1)[:, -5:].mean(1),
               "volg": np.log(dv[:, -20:].mean(1) / dv.mean(1)), "pvcorr": (z(r20) * z(v20)).mean(1), "rsi": up / (np.abs(d14).sum(1) + 1e-12),
               "don55": P[:, t] / w[:, -55:].max(1), "over": ov, "intra": it}
        return {**ext, "m12_1": g(20, 251), "m12": g(0, 251), "m6": g(0, 125), "m6_1": g(20, 125), "m3": g(0, 62), "m1": g(0, 20), "vol": vol, "hi52": P[:, t] / hi,
                "up200": P[:, t] >= m.ma(200, t), "up60": P[:, t] >= m.ma(60, t), "sharpe12": g(20, 251) / vol, "sharpe6": g(0, 125) / vol}


# ------------------------------------------------------------------ 방식(점수 → 상위 K)
def families_price():
    return {"추세(12·3개월)": lambda f: pct(f["m12_1"]) + pct(f["m3"]), "12개월 모멘텀": lambda f: f["m12_1"], "6개월 모멘텀": lambda f: f["m6"],
            "3개월 모멘텀": lambda f: f["m3"], "위험조정 모멘텀": lambda f: f["sharpe12"], "위험조정 6개월": lambda f: f["sharpe6"], "52주 신고가 근접": lambda f: f["hi52"] + f["m12_1"] * 1e-3,
            "모멘텀×변동성": lambda f: pct(f["m12_1"]) + pct(f["vol"]), "저변동성": lambda f: -f["vol"], "1개월 반전": lambda f: -f["m1"],
            "12개월 반전": lambda f: -f["m12_1"], "추세 기울기×직선성": lambda f: f["clenow"], "시장 뺀 모멘텀": lambda f: f["resid"], "가속": lambda f: f["accel"],
            "고베타": lambda f: f["beta"], "저베타": lambda f: -f["beta"], "고변동성": lambda f: f["vol"], "거래대금 급증": lambda f: f["volg"], "급증+모멘텀": lambda f: pct(f["volg"]) + pct(f["m6"]),
            "주가·거래량 동행": lambda f: f["pvcorr"], "RSI 높음": lambda f: f["rsi"], "RSI 낮음": lambda f: -f["rsi"], "55일 돌파": lambda f: f["don55"] + f["m6"] * 1e-3,
            "밤사이 모멘텀": lambda f: f["over"], "장중 모멘텀": lambda f: f["intra"], "왜도 낮음": lambda f: -f["skew"], "최근 급등 피하기": lambda f: pct(f["m12_1"]) - pct(f["max5"]),
            "거래 적음": lambda f: f["illiq"]}


def fam_fund():
    def W(**k):
        return lambda q: sum(v * q[n] for n, v in k.items())
    return {"사이트 점수": W(growth=45, trend=25, quality=15, value=10, low_vol=5), "성장+추세": W(growth=50, trend=50), "성장만": W(growth=1),
            "성장+추세+퀄리티": W(growth=1, trend=1, quality=1), "퀄리티+추세": W(quality=1, trend=1), "가치+추세": W(value=1, trend=1), "가치만": W(value=1), "퀄리티만": W(quality=1),
            "성장+추세(고변동)": lambda q: q["growth"] + q["trend"] + (100 - q["low_vol"])}


KS = (1, 2, 3, 4, 5, 8)


def run_batch(m, days, idx, w, buy, sell, rf):
    """idx[S,J,K] 종목번호(-1=빈자리), w[S,J,K] 비중. 신호 다음 날 종가에 매매. 돌려줌: 기간 수익률 [S,J]"""
    ex = np.array([d + 1 for d in days] + [len(m.dates) - 1])
    J = len(days)
    P0, P1 = m.P[:, ex[:-1]], m.P[:, ex[1:]]
    with np.errstate(all="ignore"):
        G = (P1 / P0).T                          # [J,N]
    G = np.nan_to_num(G, nan=1.0)
    g = G[np.arange(J)[None, :, None], np.maximum(idx, 0)]
    g = np.where(idx < 0, 1.0, g)
    nd = np.diff(ex)
    cash = 1 - w.sum(2)
    gross = (w * g).sum(2) + cash * (1 + rf) ** (nd / 252)[None, :]
    drift = w * g / gross[:, :, None]            # 다음 매매 직전 비중
    same = idx[:, 1:, :, None] == idx[:, :-1, None, :]                 # [S,J-1,K,K]
    prev_in_new = (same * drift[:, :-1, None, :]).sum(3)                # 새 종목이 직전에 가진 비중
    dw = w[:, 1:] - prev_in_new
    b = np.maximum(dw, 0).sum(2)
    s = np.maximum(-dw, 0).sum(2) + (drift[:, :-1] * (~same.any(2))).sum(2)
    tc = np.zeros_like(gross)
    tc[:, 1:] = b * buy + s * sell
    tc[:, 0] = w[:, 0].sum(1) * buy
    turn = np.zeros_like(gross); turn[:, 1:] = (b + s) / 2
    return gross * (1 - tc) - 1, turn


def month_of(m, days):
    return np.array([m.dates[d + 1][:7] for d in days])


def to_monthly(R, mk, months):
    out = np.zeros((len(R), len(months)))
    L = np.log1p(np.maximum(R, -0.9999))
    for j, k in enumerate(months):
        s = mk == k
        out[:, j] = np.expm1(L[:, s].sum(1))
    return out


def stat(R):
    """R[S,months] → cagr, mdd"""
    n = np.cumprod(1 + R, 1)
    c = n[:, -1] ** (12 / R.shape[1]) - 1
    pk = np.maximum.accumulate(np.concatenate([np.ones((len(R), 1)), n], 1), 1)[:, 1:]
    return c, (n / pk - 1).min(1)


def grid(m, pools, fams, feats, buy, sell, rf, months, tag, ks=KS, freqs=("M", "W")):
    """모든 조합 → 이름 목록, 월별 수익률"""
    names, out, turns = [], [], []
    mk_up = {t: m.I[t] >= m.ima[t] for t in set(m.M) | set(m.W)}
    for fq in freqs:
        days = m.M if fq == "M" else m.W
        for pn, (kind, n) in pools.items():
            pl = [m.pool(t, kind, n) for t in days]
            for fn, f in fams.items():
                sc = []
                for t, p in zip(days, pl):
                    ft = {k: v[p] for k, v in feats[t].items()}
                    x = np.where(np.isnan(f(ft)), -1e9, f(ft))
                    sc.append((x, ft["up200"]))
                idx, w, nm = [], [], []
                for k, st, mf in itertools.product(ks, (0, 1), (0, 1)):
                    I = np.full((len(days), max(ks)), -1)
                    for j, ((x, up), p) in enumerate(zip(sc, pl)):
                        if mf and not mk_up[days[j]]:
                            continue
                        y = np.where(up, x, -1e9) if st else x
                        o = np.argsort(-y)[:k]
                        o = o[y[o] > -1e8]
                        I[j, :len(o)] = p[o]
                    W_ = np.where(I >= 0, 1.0 / k, 0.0)
                    idx.append(I); w.append(W_); nm.append((tag, fq, pn, fn, k, st, mf))
                R, tn = run_batch(m, days, np.array(idx), np.array(w), buy, sell, rf)
                out.append(to_monthly(R, month_of(m, days), months)); names += nm
                turns.append(tn.sum(1) / (len(months) / 12))
        say(tag, fq, "완료", len(names))
    return names, np.concatenate(out), np.concatenate(turns)


def walk(names, R, months, first="2020", top=1, by="cagr", hist=None):
    """해마다: 그 전까지의 성과로 1등(top 개 평균)을 골라 다음 1년. 돌려줌: 표본 밖 월 수익률, 고른 이름"""
    yrs = sorted({k[:4] for k in months if k[:4] >= first})
    r, pick = [], []
    for y in yrs:
        a = np.array([k[:4] < y for k in months]); b = np.array([k[:4] == y for k in months])
        A = R[:, a]
        if by == "cagr":
            s = np.log1p(A).sum(1)
        elif by == "sharpe":
            s = A.mean(1) / (A.std(1) + 1e-9)
        else:
            c, d = stat(A); s = c / np.maximum(-d, 0.05)
        o = np.argsort(-s)[:top]
        r.append(R[o][:, b].mean(0)); pick.append((y, [names[i] for i in o[:1]], round(float(np.prod(1 + r[-1]) - 1) * 100, 1)))
    return np.concatenate(r), pick


def brief(x):
    c, d = stat(np.asarray(x)[None])
    return f"연 {c[0] * 100:5.1f}% / 최대손실 {d[0] * 100:6.1f}%"


def report(tag, names, R, months, bench=None):
    c, d = stat(R)
    cut = np.array([k <= "2021-12" for k in months])
    c1, d1 = stat(R[:, cut]); c2, d2 = stat(R[:, ~cut])
    say(f"==== {tag}: {len(names)}가지")
    for th in (0.2, 0.3, 0.4, 0.5):
        print(f"   전체 기간 연 {th * 100:.0f}% 이상: {(c >= th).sum()}가지 | 앞 기간 {(c1 >= th).sum()} | 뒤 기간 {(c2 >= th).sum()} | 둘 다 {((c1 >= th) & (c2 >= th)).sum()}")
    print("   가운데 값 전체", round(np.median(c) * 100, 1), "앞", round(np.median(c1) * 100, 1), "뒤", round(np.median(c2) * 100, 1), "| 앞·뒤 순위 상관", round(float(np.corrcoef(pd.Series(c1).rank(), pd.Series(c2).rank())[0, 1]), 2))
    print("   -- 전체 기간 상위 20")
    for i in np.argsort(-c)[:20]:
        print("    ", names[i], f"전체 {c[i] * 100:.1f}/{d[i] * 100:.0f} 앞 {c1[i] * 100:.1f} 뒤 {c2[i] * 100:.1f}")
    print("   -- 앞 기간(~2021) 상위 15 → 뒤 기간")
    o = np.argsort(-c1)[:15]
    for i in o:
        print("    ", names[i], f"앞 {c1[i] * 100:.1f} → 뒤 {c2[i] * 100:.1f}/{d2[i] * 100:.0f}")
    for q in (10, 50, 100):
        o = np.argsort(-c1)[:q]
        print(f"   앞 기간 상위 {q}개의 앞 {c1[o].mean() * 100:.1f} → 뒤 평균 {c2[o].mean() * 100:.1f} (가운데 {np.median(c2[o]) * 100:.1f}, 40% 이상 {(c2[o] >= .4).sum()}개)")
    for by in ("cagr", "sharpe", "calmar"):
        for top in (1, 10):
            r, p = walk(names, R, months, top=top, by=by)
            print(f"   해마다 다시 고르기({by}, 상위 {top}): {brief(r)}", p if top == 1 else "")
    if bench is not None:
        b = np.array([k >= "2020" for k in months])
        print("   비교 지수: 전체", brief(bench), "| 2020~", brief(np.asarray(bench)[b]), "| 앞", brief(np.asarray(bench)[cut]), "| 뒤", brief(np.asarray(bench)[~cut]))


# ------------------------------------------------------------------ 실행부
RF = 0.025


def months_of(m):
    return sorted({m.dates[d + 1][:7] for d in m.M})


def index_monthly(m, months, x=None):
    x = m.I if x is None else x
    ex = [d + 1 for d in m.M] + [len(m.dates) - 1]
    r = {m.dates[a][:7]: x[b] / x[a] - 1 for a, b in zip(ex[:-1], ex[1:])}
    return np.array([r[k] for k in months])


def all_feats(m):
    return {t: price_feats(m, t) for t in sorted(set(m.M) | set(m.W))}


def fund_feats(m, n=100):
    """사이트와 같은 계산(그날까지 접수된 SEC 공시)으로 항목 점수"""
    from collector import backtest_us as bu, sec_us, strategy
    from collector.util import session
    cfg = yaml.safe_load(open("config/scoring.yaml"))
    sel = cfg["strategy"]["selection"]
    ma = np.full_like(m.P, np.nan); ma[:, 200:] = (m.cs[:, 200:] - m.cs[:, :-200]) / 200
    ma60 = np.full_like(m.P, np.nan); ma60[:, 60:] = (m.cs[:, 60:] - m.cs[:, :-60]) / 60
    fin = {c: sec_us.load(c) for c in m.codes if (Path("data/fin_us") / f"{c}.json").exists()}
    fx = sec_us.FX(session(), days=4400)
    pool = bu.Pool(m.P, m.shares, m.codes, dict(zip(m.codes, m.names)), dict(zip(m.codes, m.sec)), fin, fx, m.dates, ma, ma60)
    ci = {c: i for i, c in enumerate(m.codes)}
    out = {}
    for t in sorted(set(m.M) | set(m.W)):
        L = pool.at(t, n)
        strategy.pick_scores(L, sel)
        q = {k: np.full(len(m.codes), np.nan) for k in ("quality", "value", "growth", "trend", "low_vol")}
        for s in L:
            for k in q:
                q[k][ci[s["code"]]] = s["pick"][k]
        q["up200"] = m.P[:, t] >= ma[:, t]
        out[t] = q
    return out, pool, bu


def main_load():
    build_macro(); say("금리·환율·나스닥100")
    build_us(); build_kr()
    for n in ("us", "kr"):
        m = Mkt(n, "2017-04")
        say(n, "종목", len(m.codes), m.dates[0], m.dates[-1], "의심 자료 제외", m.bad[:30])
        for c in (("NVDA", "2024-06-05", "2024-06-13"), ("005930", "2018-04-25", "2018-05-10")):
            if c[0] in m.codes:
                i = m.codes.index(c[0])
                for j, d in enumerate(m.dates):
                    if c[1] <= d <= c[2]:
                        print("   ", c[0], d, round(m.P[i, j], 2), int(m.V[i, j]))
        for y in ("2005", "2010", "2015", "2017", "2020"):
            j = next(j for j, d in enumerate(m.dates) if d >= y)
            print("   ", y, "자료가 있는 종목", int((~np.isnan(m.P[:, j])).sum()))


def save_res(tag, names, R, months, turns):
    np.savez_compressed(CD / f"res_{tag}.npz", names=np.array([json.dumps(n, ensure_ascii=False) for n in names]), R=R.astype(np.float32), months=np.array(months), turns=turns)


def main_us():
    m = Mkt("us", "2017-04")
    months = months_of(m)
    say("미국", len(m.codes), months[0], months[-1])
    F = all_feats(m)
    say("가격 재료")
    N, R, T = grid(m, {"시총100": ("mc", 100), "거래대금100": ("dv", 100), "시총200": ("mc", 200)}, families_price(), F, .0015, .0015, RF, months, "가격")
    Q, pool, bu = fund_feats(m)
    say("재무 재료")
    N2, R2, T2 = grid(m, {"시총100": ("mc", 100)}, fam_fund(), Q, .0015, .0015, RF, months, "재무")
    names, R, T = N + N2, np.concatenate([R, R2]), np.concatenate([T, T2])
    save_res("us", names, R, months, T)
    report("미국 종목", names, R, months, index_monthly(m, months))
    # 검산: 같은 방식을 매일 계산하는 기존 엔진으로
    fam = fam_fund()["성장+추세"]
    for k in (3, 8):
        i = names.index(("재무", "M", "시총100", "성장+추세", k, 1, 0))

        def ch(t, prev, k=k):
            p = m.pool(t, "mc", 100); x = fam({a: b[p] for a, b in Q[t].items()}); y = np.where(Q[t]["up200"][p], x, -1e9); o = np.argsort(-y)[:k]
            return {m.codes[p[a]]: 1 / k for a in o if y[a] > -1e8}
        nav, to, _ = bu.simulate(m.M, ch, m.P, m.codes, m.M[0], 1.0, .0015, 1.025 ** (1 / 252) - 1)
        yy = (len(nav) - 1) / 252
        print("   검산", k, "기존 엔진", round((nav[-1] ** (1 / yy) - 1) * 100, 2), "일별 최대손실", round(bu.mdd_info(nav)[0] * 100, 1), "| 새 엔진", brief(R[i]), "회전", round(to * 100), round(T[i] * 100))
    rnd(m, months, .0015, .0015)


def rnd(m, months, b, s, n=3000):
    """매달 무작위로 K종목: 운만으로 나오는 범위"""
    g = np.random.default_rng(7)
    pl = [m.pool(t, "mc", 100) for t in m.M]
    for k in (1, 3, 5):
        I = np.stack([np.stack([p[g.choice(100, k, replace=False)] for p in pl]) for _ in range(n)])
        R = to_monthly(run_batch(m, m.M, I, np.full(I.shape, 1 / k), b, s, RF)[0], month_of(m, m.M), months)
        c, d = stat(R)
        print(f"   무작위 {k}종목 {n}번: 가운데 {np.median(c) * 100:.1f} 상위 5% {np.quantile(c, .95) * 100:.1f} 상위 1% {np.quantile(c, .99) * 100:.1f} 최고 {c.max() * 100:.1f} | 40% 이상 {(c >= .4).sum()}번")


def main_kr():
    m = Mkt("kr", "2017-04")
    months = months_of(m)
    say("국내", len(m.codes), months[0], months[-1])
    F = all_feats(m)
    N, R, T = grid(m, {"시총100": ("mc", 100), "시총200": ("mc", 200), "시총400": ("mc", 400)}, families_price(), F, .00115, .00315, RF, months, "국내")
    save_res("kr", N, R, months, T)
    report("국내 종목", N, R, months, index_monthly(m, months))
    rnd(m, months, .00115, .00315)


def lev_nav(p, rf, L, on, sp=0.004, fee=None):
    from collector import backtest_lev as bl
    r = np.concatenate([[0.0], p[1:] / p[:-1] - 1]); rfd = np.concatenate([[0.0], rf[:-1]]) / 252
    L = np.broadcast_to(L, p.shape)
    f = np.where(L > 1, bl.FEE, 0.002)
    lr = L * r - np.maximum(L - 1, 0) * (rfd + sp / 252) - f / 252
    day = np.where(on, lr, rfd)
    ch = np.concatenate([[0.0], np.abs(np.where(on, L, 0)[1:] - np.where(on, L, 0)[:-1])])
    return np.cumprod((1 + np.maximum(day, -1)) * (1 - 0.001 * np.minimum(ch, 1)))


def main_lev():
    from collector import backtest_lev as bl
    js = json.loads((CD / "macro.json").read_text())
    dates = [d for d, _ in js["ndx"]]; p = np.array([v for _, v in js["ndx"]], float); rf = bl.align(dates, js["rf"]) / 100
    navs, names = [], []
    for n, fq, L in itertools.product((0, 50, 100, 150, 200, 250), ("D", "W", "M"), (1, 2, 3)):
        if n == 0 and fq != "M":
            continue
        bl.MA = n or 200
        on = bl.hold_mask(p, dates, fq) if n else np.ones(len(p), bool)
        navs.append(lev_nav(p, rf, L, on)); names.append(("나스닥100", fq, f"{n}일선" if n else "계속 보유", f"{L}배"))
    v = np.full(len(p), np.nan); lr = np.concatenate([[0], np.diff(np.log(p))])
    v[20:] = [lr[i - 19:i + 1].std() * 252 ** .5 for i in range(20, len(p))]
    for tgt, n in itertools.product((.2, .3, .4), (0, 200)):
        bl.MA = 200
        on = bl.hold_mask(p, dates, "M") if n else np.ones(len(p), bool)
        L = np.concatenate([[1.0, 1.0], np.clip(tgt / np.nan_to_num(v[:-2], nan=.2), 0, 3)])
        navs.append(lev_nav(p, rf, L, on)); names.append(("나스닥100", "D", f"변동성 {tgt * 100:.0f}% 맞춤", "200일선" if n else "계속"))
    NAV = np.array(navs)
    ends = [i for i in range(len(dates) - 1) if dates[i][:7] != dates[i + 1][:7]] + [len(dates) - 1]
    mk = [dates[i][:7] for i in ends]
    a = next(i for i, k in enumerate(mk) if k == "1988-01")
    Rm = NAV[:, ends][:, 1:] / NAV[:, ends][:, :-1] - 1
    mk = mk[1:]
    s = [i for i, k in enumerate(mk) if "2017-05" <= k <= "2026-12"]
    R = Rm[:, s]; months = [mk[i] for i in s]
    save_res("lev", names, R, months, np.zeros(len(names)))
    report("나스닥100 배수", names, R, months)
    c, d = stat(Rm[:, a:]); print("   -- 1988년부터 전체")
    for i in np.argsort(-c)[:12]:
        print("    ", names[i], f"{c[i] * 100:.1f}/{d[i] * 100:.0f}")


def load_res(tag):
    z = np.load(CD / f"res_{tag}.npz")
    return [tuple(json.loads(x)) for x in z["names"]], z["R"].astype(float), [str(x) for x in z["months"]], z["turns"]


def main_table():
    """집중도(몇 종목)와 방식별 표: 한 칸의 운이 아니라 이웃까지 고르게 좋은지"""
    N, R, months, T = load_res("us")
    ix = {n: i for i, n in enumerate(N)}
    c, d = stat(R); cut = np.array([k <= "2021-12" for k in months]); c1, _ = stat(R[:, cut]); c2, _ = stat(R[:, ~cut])
    mom = ["추세(12·3개월)", "12개월 모멘텀", "6개월 모멘텀", "3개월 모멘텀", "위험조정 모멘텀", "위험조정 6개월", "52주 신고가 근접", "추세 기울기×직선성", "시장 뺀 모멘텀", "급증+모멘텀", "모멘텀×변동성", "최근 급등 피하기"]
    for st, mf in ((0, 0), (1, 0), (0, 1)):
        print("== 200일선", st, "시장 필터", mf, "(전체/최대손실 | 앞 → 뒤)")
        for fq in ("M", "W"):
            for pn in ("시총100", "거래대금100", "시총200"):
                for f in mom:
                    print("  ", fq, pn, f.ljust(12), " ".join(f"[{k}] {c[i] * 100:5.1f}/{d[i] * 100:4.0f} {c1[i] * 100:4.0f}→{c2[i] * 100:4.0f}" for k in KS for i in [ix[("가격", fq, pn, f, k, st, mf)]]))
                A = [[ix[("가격", fq, pn, f, k, st, mf)] for f in mom] for k in KS]
                print("  ", fq, pn, "** 12방식 평균", " ".join(f"[{k}] {c[a].mean() * 100:5.1f}/{d[a].mean() * 100:4.0f} {c1[a].mean() * 100:4.0f}→{c2[a].mean() * 100:4.0f}" for k, a in zip(KS, A)))
    print("== 재무를 함께 본 방식")
    for fq in ("M", "W"):
        for f in fam_fund():
            for st in (0, 1):
                print("  ", fq, f.ljust(12), st, " ".join(f"[{k}] {c[i] * 100:5.1f}/{d[i] * 100:4.0f} {c1[i] * 100:4.0f}→{c2[i] * 100:4.0f}" for k in KS for i in [ix[("재무", fq, "시총100", f, k, st, 0)]]))


def main_detail():
    """대표 방식 몇 개: 해마다 성적, 담은 종목, 일별 최대손실"""
    from collector import backtest_us as bu
    m = Mkt("us", "2017-04"); months = months_of(m)
    fam = families_price()
    for fn, kind, n, k, fq in (("추세(12·3개월)", "mc", 200, 1, "M"), ("추세(12·3개월)", "mc", 100, 1, "M"), ("추세(12·3개월)", "mc", 100, 2, "M"), ("추세(12·3개월)", "mc", 100, 3, "M"), ("추세(12·3개월)", "mc", 200, 3, "M"), ("추세(12·3개월)", "dv", 100, 3, "M"),
                               ("추세(12·3개월)", "mc", 100, 5, "M"), ("12개월 모멘텀", "mc", 100, 3, "M"), ("6개월 모멘텀", "dv", 100, 2, "W"), ("6개월 모멘텀", "mc", 100, 3, "M")):
        F = {}

        def ch(t, prev):
            p = m.pool(t, kind, n)
            if t not in F:
                F[t] = price_feats(m, t)
            x = fam[fn]({a: b[p] for a, b in F[t].items()}); o = np.argsort(-np.where(np.isnan(x), -1e9, x))[:k]
            return {m.codes[p[a]]: 1 / k for a in o}
        nav, to, holds = bu.simulate(m.M if fq == "M" else m.W, ch, m.P, m.codes, m.M[0], 1.0, .0015, 1.025 ** (1 / 252) - 1)
        yy = (len(nav) - 1) / 252
        d0 = m.dates[m.M[0]:]
        yr, pv = {}, 1.0
        for i, d in enumerate(d0):
            if i + 1 == len(d0) or d0[i + 1][:4] != d[:4]:
                yr[d[:4]] = round((nav[i] / pv - 1) * 100); pv = nav[i]
        tax = np.prod([1 + (x / 100 * (.78 if x > 0 else 1)) for x in yr.values()]) ** (1 / yy) - 1
        print(f"## {fn} {kind}{n} {k}종목 {fq}: 연 {(nav[-1] ** (1 / yy) - 1) * 100:.1f}% (양도세 22% 뒤 {tax * 100:.1f}%) 일별 최대손실 {bu.mdd_info(nav)[0] * 100:.1f}% 회전 {to * 100:.0f}% 해마다 {yr}")
        L = [(m.dates[t][:7], "·".join(h)) for t, h in holds.items()]
        if fq == "M":
            out, last = [], None
            for a, b in L:
                if b != last:
                    out.append(f"{a} {b}")
                last = b
            print("     ", " | ".join(out))
        # 어떤 종목이 벌어 줬나
        g = {}
        ts = sorted(holds)
        ci = {c: i for i, c in enumerate(m.codes)}
        for a, b in zip(ts, ts[1:] + [len(m.dates) - 2]):
            for c, w in holds[a].items():
                g[c] = g.get(c, 0) + w * np.log(m.P[ci[c], b + 1] / m.P[ci[c], a + 1])
        s = sorted(g.items(), key=lambda x: -x[1])
        print("      기여(로그 합):", [(c, round(v, 2)) for c, v in s[:10]], "…", [(c, round(v, 2)) for c, v in s[-6:]])


def main_long():
    """같은 방식을 2006~2017 봄에도(2008년 금융위기 포함). 지금 상장된 종목만이라 실제보다 좋게 나온다"""
    z = [str(x) for x in np.load(CD / "us_long.npz")["dates"]]
    m = Mkt("us_long", z[275][:7]); months = months_of(m)
    print("   시작", z[0], months[0])
    F = all_feats_m(m)
    keep = {k: v for k, v in families_price().items() if k in ("추세(12·3개월)", "12개월 모멘텀", "6개월 모멘텀", "3개월 모멘텀", "추세 기울기×직선성", "시장 뺀 모멘텀", "저변동성", "52주 신고가 근접")}
    N, R, T = grid(m, {"시총100": ("mc", 100), "거래대금100": ("dv", 100), "시총200": ("mc", 200)}, keep, F, .0015, .0015, RF, months, "가격", freqs=("M",))
    a = np.array([k < "2017-05" for k in months])
    c, d = stat(R[:, a]); e, h = stat(R[:, ~a]); al, dl = stat(R)
    b = index_monthly(m, months); print("S&P500 2006~2017.4", brief(b[a]), "| 2017.5~", brief(b[~a]))
    for i, n in enumerate(N):
        if n[5] == 0 and n[6] == 0:
            print("  ", n[2], n[3], n[4], f"2006~2017.4: {c[i] * 100:.1f}/{d[i] * 100:.0f} | 2017.5~: {e[i] * 100:.1f}/{h[i] * 100:.0f} | 20년: {al[i] * 100:.1f}/{dl[i] * 100:.0f}")


def main_all():
    """지금 시총 30억 달러 이상만 → 상장 종목 전부로 넓히면 같은 방식의 성적이 얼마나 달라지나"""
    build_us("us_all", 45, 0.0)
    m = Mkt("us_all", "2017-04"); months = months_of(m)
    say("전체 상장", len(m.codes), "이어 붙인 종목", len(m.fixed), m.fixed[:25], "뺀 종목", len(m.bad))
    small = {c for c in m.codes} - {str(x) for x in np.load(CD / "us.npz")["meta"][:, 0]}
    for y in ("2018-06", "2021-01", "2021-06", "2024-03", "2026-06"):
        t = next(t for t in m.M if m.dates[t][:7] == y); p = m.pool(t, "dv", 100)
        print("   ", y, "거래대금 100위 안에 있던, 지금은 작아진 회사", [m.codes[i] for i in p if m.codes[i] in small][:25])
    F = all_feats(m)
    N, R, T = grid(m, {"시총100": ("mc", 100), "거래대금100": ("dv", 100), "거래대금200": ("dv", 200), "시총200": ("mc", 200)}, families_price(), F, .0015, .0015, RF, months, "전체")
    save_res("us_all", N, R, months, T)
    report("미국 전체 상장", N, R, months, index_monthly(m, months))
    N0, R0, _, _ = load_res("us"); i0 = {n[1:]: i for i, n in enumerate(N0) if n[0] == "가격"}
    c, d = stat(R); c0, d0 = stat(R0); cut = np.array([k <= "2021-12" for k in months]); c1, _ = stat(R[:, cut]); c2, _ = stat(R[:, ~cut])
    fams = ["추세(12·3개월)", "12개월 모멘텀", "6개월 모멘텀", "3개월 모멘텀", "위험조정 모멘텀", "위험조정 6개월", "추세 기울기×직선성", "시장 뺀 모멘텀", "급증+모멘텀"]
    ix = {n: i for i, n in enumerate(N)}
    print("   == 살아남은 종목만 → 전체 상장 (전체 기간 연수익/최대손실 | 앞 → 뒤), 200일선 규칙 켬")
    for fq in ("M", "W"):
        for pn in ("시총100", "시총200", "거래대금100", "거래대금200"):
            for f in fams:
                print("  ", fq, pn, f.ljust(12), " ".join(f"[{k}] {('%5.1f' % (c0[i0[(fq, pn, f, k, 1, 0)]] * 100)) if (fq, pn, f, k, 1, 0) in i0 else '  -  '}→{c[i] * 100:5.1f}/{d[i] * 100:4.0f} {c1[i] * 100:4.0f}→{c2[i] * 100:4.0f}" for k in KS for i in [ix[("전체", fq, pn, f, k, 1, 0)]]))
            A = [[ix[("전체", fq, pn, f, k, 1, 0)] for f in fams] for k in KS]
            print("  ", fq, pn, "** 9방식 평균", " ".join(f"[{k}] {c[a].mean() * 100:5.1f}/{d[a].mean() * 100:4.0f} {c1[a].mean() * 100:4.0f}→{c2[a].mean() * 100:4.0f}" for k, a in zip(KS, A)))


def load_yahoo():
    """야후 일봉(주식 병합·분할이 가격과 거래량에 똑같이 반영됨)으로, 한 번이라도 거래대금이 컸던 상장사 전부"""
    import yfinance as yf
    f = CD / "us_y.npz"
    z = np.load(CD / "us_all.npz"); dates = [str(d) for d in z["dates"]]; meta = z["meta"]; px = z["px"]
    codes = [str(c) for c in meta[:, 0]]
    for c, a, b in (("GE", "2021-07-28", "2021-08-04"), ("AMC", "2023-08-22", "2023-08-28"), ("SPCE", "2021-02-10", "2021-02-13"), ("PLUG", "2021-01-25", "2021-01-28"), ("JAGX", "2018-06-01", "2018-06-06"), ("WHLR", "2018-06-01", "2018-06-06")):
        if c in codes:
            i = codes.index(c)
            print("  ", c, [(d, round(float(px[3, i, j]), 2), int(px[4, i, j])) for j, d in enumerate(dates) if a <= d <= b])
    if f.exists():
        return
    C, V = px[3].astype(float), np.nan_to_num(px[4]).astype(float)
    dv = np.nan_to_num(C * V)
    cs = np.cumsum(dv, 1); d60 = np.zeros_like(cs); d60[:, 60:] = cs[:, 60:] - cs[:, :-60]
    need = set()
    for t in range(560, len(dates), 5):
        need |= set(np.argsort(-d60[:, t])[:300].tolist())
    big = {str(c) for c in np.load(CD / "us.npz")["meta"][:, 0]}
    L = sorted(need | {i for i, c in enumerate(codes) if c in big})
    say("야후에서 받을 종목", len(L), "그중 지금 작은 회사", sum(1 for i in L if codes[i] not in big))
    miss = []

    def one(i):
        t = codes[i].replace(".", "-")
        for k in range(4):
            try:
                h = yf.Ticker(t).history(start=dates[0], auto_adjust=False, actions=False, timeout=20)
                if len(h) > 130:
                    return i, h[["Open", "High", "Low", "Close", "Volume"]].copy()
                return i, None
            except Exception as e:  # noqa: BLE001
                if "Rate" in type(e).__name__ or "429" in str(e):
                    time.sleep(20 * (k + 1))
                else:
                    time.sleep(2)
        return i, None
    ix = {d: j for j, d in enumerate(dates)}
    M, A = [], []
    with ThreadPoolExecutor(6) as ex:
        for k, (i, h) in enumerate(ex.map(one, L)):
            if k % 200 == 0:
                say("  야후", k, "못 받음", len(miss))
            if h is None:
                miss.append(codes[i]); continue
            a = np.full((5, len(dates)), np.nan, np.float32)
            for d, row in zip(h.index.strftime("%Y-%m-%d"), h.to_numpy()):
                j = ix.get(d)
                if j is not None:
                    a[:, j] = row
            M.append(meta[i]); A.append(a)
    np.savez_compressed(f, dates=z["dates"], index=z["index"], meta=np.array(M), px=np.stack(A, 1))
    say("받음", len(M), "못 받음", len(miss), miss[:40])


def main_y():
    m = Mkt("us_y", "2017-04"); months = months_of(m)
    big = {str(c) for c in np.load(CD / "us.npz")["meta"][:, 0]}
    say("야후 자료", len(m.codes), "뺀 종목", len(m.bad), m.bad[:30])
    for y in ("2018-06", "2020-07", "2021-02", "2021-06", "2022-06", "2024-03", "2025-10", "2026-06"):
        t = next(t for t in m.M if m.dates[t][:7] == y); p = m.pool(t, "dv", 100)
        print("   ", y, "거래대금 100위 안에 있던, 지금은 작아진 회사", [m.codes[i] for i in p if m.codes[i] not in big])
    F = all_feats(m)
    N, R, T = grid(m, {"거래대금100": ("dv", 100), "거래대금200": ("dv", 200), "거래대금50": ("dv", 50)}, families_price(), F, .0015, .0015, RF, months, "야후")
    save_res("us_y", N, R, months, T)
    report("미국 전체 상장(야후, 진짜 거래대금)", N, R, months, index_monthly(m, months))
    # 같은 자료에서 '지금도 큰 회사'만 남기면(생존편향이 있는 셈법)
    keep = np.array([c in big for c in m.codes]); full = m.dcs.copy(); m.dcs = np.where(keep[:, None], m.dcs, 0)
    N1, R1, _ = grid(m, {"거래대금100": ("dv", 100)}, families_price(), F, .0015, .0015, RF, months, "야후-큰회사만")
    m.dcs = full
    c, d = stat(R); c0, d0 = stat(R1); cut = np.array([k <= "2021-12" for k in months]); c1, _ = stat(R[:, cut]); c2, _ = stat(R[:, ~cut])
    i0 = {n[1:]: i for i, n in enumerate(N1)}; ix = {n: i for i, n in enumerate(N)}
    fams = ["추세(12·3개월)", "12개월 모멘텀", "6개월 모멘텀", "3개월 모멘텀", "위험조정 모멘텀", "위험조정 6개월", "추세 기울기×직선성", "시장 뺀 모멘텀", "급증+모멘텀"]
    for st in (1, 0):
        print(f"   == 지금도 큰 회사만 → 작아진 회사까지 (전체 연수익/최대손실 | 앞 → 뒤), 200일선 규칙 {st}")
        for fq in ("M", "W"):
            for pn in ("거래대금50", "거래대금100", "거래대금200"):
                for f in fams:
                    print("  ", fq, pn, f.ljust(12), " ".join(f"[{k}] {('%5.1f' % (c0[i0[(fq, pn, f, k, st, 0)]] * 100)) if (fq, pn, f, k, st, 0) in i0 else '  -  '}→{c[i] * 100:5.1f}/{d[i] * 100:4.0f} {c1[i] * 100:4.0f}→{c2[i] * 100:4.0f}" for k in KS for i in [ix[("야후", fq, pn, f, k, st, 0)]]))
                A = [[ix[("야후", fq, pn, f, k, st, 0)] for f in fams] for k in KS]
                B = [[i0[(fq, pn, f, k, st, 0)] for f in fams] for k in KS] if pn == "거래대금100" else [None] * len(KS)
                print("  ", fq, pn, "** 9방식 평균", " ".join(f"[{k}] {('%5.1f' % (c0[b].mean() * 100)) if b else '  -  '}→{c[a].mean() * 100:5.1f}/{d[a].mean() * 100:4.0f} {c1[a].mean() * 100:4.0f}→{c2[a].mean() * 100:4.0f}" for k, a, b in zip(KS, A, B)))
    rnd_dv(m, months)


def rnd_dv(m, months, n=3000):
    g = np.random.default_rng(7); pl = [m.pool(t, "dv", 100) for t in m.M]
    for k in (3, 5):
        I = np.stack([np.stack([p[g.choice(100, k, replace=False)] for p in pl]) for _ in range(n)])
        c, d = stat(to_monthly(run_batch(m, m.M, I, np.full(I.shape, 1 / k), .0015, .0015, RF)[0], month_of(m, m.M), months))
        print(f"   무작위 {k}종목 {n}번(거래대금100): 가운데 {np.median(c) * 100:.1f} 상위 5% {np.quantile(c, .95) * 100:.1f} 상위 1% {np.quantile(c, .99) * 100:.1f} 최고 {c.max() * 100:.1f}")


def table(tag, first, pools, fams, freqs=("M", "W"), sts=((0, 0), (1, 0), (0, 1), (1, 1))):
    N, R, months, T = load_res(tag)
    ix = {n: i for i, n in enumerate(N)}
    c, d = stat(R); cut = np.array([k <= "2021-12" for k in months]); c1, _ = stat(R[:, cut]); c2, _ = stat(R[:, ~cut])
    for st, mf in sts:
        print(f"== {tag} 200일선 {st} 시장 필터 {mf} (전체/최대손실 | 앞 → 뒤)")
        for fq in freqs:
            for pn in pools:
                for f in fams:
                    print("  ", fq, pn, f.ljust(12), " ".join(f"[{k}] {c[i] * 100:5.1f}/{d[i] * 100:4.0f} {c1[i] * 100:4.0f}→{c2[i] * 100:4.0f}" for k in KS for i in [ix[(first, fq, pn, f, k, st, mf)]]))
                A = [[ix[(first, fq, pn, f, k, st, mf)] for f in fams] for k in KS]
                print("  ", fq, pn, f"** {len(fams)}방식 평균", " ".join(f"[{k}] {c[a].mean() * 100:5.1f}/{d[a].mean() * 100:4.0f} {c1[a].mean() * 100:4.0f}→{c2[a].mean() * 100:4.0f}" for k, a in zip(KS, A)))


MOM = ["추세(12·3개월)", "12개월 모멘텀", "6개월 모멘텀", "3개월 모멘텀", "위험조정 모멘텀", "위험조정 6개월", "추세 기울기×직선성", "시장 뺀 모멘텀", "급증+모멘텀", "모멘텀×변동성", "52주 신고가 근접", "RSI 높음", "장중 모멘텀"]


def fetch_yahoo(codes, start, dates, workers=6):
    """야후 일봉 → {번호: [5, 날짜]}. dates 에 있는 날만"""
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    ix = {d: j for j, d in enumerate(dates)}

    def one(t):
        for k in range(4):
            try:
                h = yf.Ticker(t).history(start=start, auto_adjust=False, actions=False, timeout=20)
                if len(h) < 130:
                    return None
                a = np.full((5, len(dates)), np.nan, np.float32)
                for d, row in zip(h.index.strftime("%Y-%m-%d"), h[["Open", "High", "Low", "Close", "Volume"]].to_numpy()):
                    j = ix.get(d)
                    if j is not None:
                        a[:, j] = row
                return a
            except Exception as e:  # noqa: BLE001
                time.sleep(20 * (k + 1) if "Rate" in type(e).__name__ or "429" in str(e) else 2)
        return None
    out = {}
    with ThreadPoolExecutor(workers) as ex:
        for k, (c, a) in enumerate(zip(codes, ex.map(one, codes))):
            if k % 300 == 0:
                say("  야후", k, "받음", len(out))
            if a is not None:
                out[k] = a
    return out


def load_long_y():
    """1998년부터(지금도 상장된 회사만 — 망한 회사가 빠져 실제보다 좋게 나온다)"""
    import yfinance as yf
    f = CD / "us_ylong.npz"
    if f.exists():
        return
    z = np.load(CD / "us_y.npz"); meta = z["meta"]
    g = yf.Ticker("^GSPC").history(start="1998-01-01", auto_adjust=False)
    dates = [d for d in g.index.strftime("%Y-%m-%d") if d <= "2026-12-30"]
    got = fetch_yahoo([str(c).replace(".", "-") for c in meta[:, 0]], "1998-01-01", dates)
    ks = sorted(got)
    np.savez_compressed(f, dates=np.array(dates), index=g["Close"].to_numpy()[:len(dates)], meta=meta[ks], px=np.stack([got[k] for k in ks], 1))
    say("받음", len(ks), dates[0], dates[-1])


def load_kr_y():
    """국내도 야후로(액면분할이 거래량에 반영됨) — 진짜 거래대금 순위"""
    f = CD / "kr_y.npz"
    if f.exists():
        return
    from collector import universe
    from collector.util import session
    mk = {x["code"]: x["market"] for x in universe.fetch_listing(session())}
    z = np.load(CD / "kr.npz"); meta = z["meta"]; dates = [str(d) for d in z["dates"]]
    T = [str(c) + (".KS" if mk.get(str(c)) == "코스피" else ".KQ") for c in meta[:, 0]]
    got = fetch_yahoo(T, dates[0], dates)
    ks = sorted(got)
    np.savez_compressed(f, dates=z["dates"], index=z["index"], meta=meta[ks], px=np.stack([got[k] for k in ks], 1))
    say("국내 받음", len(ks), "/", len(T))


COMP = {"3·6·12개월 평균": lambda f: pct(f["m12_1"]) + pct(f["m6"]) + pct(f["m3"]), "추세(12·3개월)": lambda f: pct(f["m12_1"]) + pct(f["m3"]), "12개월 모멘텀": lambda f: f["m12_1"], "6개월 모멘텀": lambda f: f["m6"],
        "위험조정 모멘텀": lambda f: f["sharpe12"], "위험조정 6개월": lambda f: f["sharpe6"], "추세 기울기×직선성": lambda f: f["clenow"], "시장 뺀 모멘텀": lambda f: f["resid"]}


def show(tag, m, pools, buy, sell, eras, sts=((1, 0),), freqs=("M", "W"), ks=(1, 2, 3, 4, 5, 8)):
    months = months_of(m); F = all_feats(m)
    N, R, T = grid(m, pools, COMP, F, buy, sell, RF, months, tag, ks=ks, freqs=freqs)
    ix = {n: i for i, n in enumerate(N)}
    b = index_monthly(m, months)
    M_ = np.array(months)
    say(tag, len(m.codes), "종목", months[0], months[-1], "뺀 종목", len(m.bad))
    for e, (x, y) in eras.items():
        a = (M_ >= x) & (M_ <= y); print("   지수", e, brief(b[a]))
    for st, mf in sts:
        for fq in freqs:
            for pn in pools:
                for f in COMP:
                    out = []
                    for k in ks:
                        i = ix[(tag, fq, pn, f, k, st, mf)]
                        out.append(f"[{k}] " + " ".join(f"{stat(R[i:i + 1][:, (M_ >= x) & (M_ <= y)])[0][0] * 100:4.0f}/{stat(R[i:i + 1][:, (M_ >= x) & (M_ <= y)])[1][0] * 100:4.0f}" for x, y in eras.values()))
                    print("  ", fq, pn, f"200일{st} 시장{mf}", f.ljust(11), " ".join(out))
    return N, R, months, T


def main_eras():
    m = Mkt("us_ylong", "1999-06")
    N, R, months, T = show("미국 장기", m, {"거래대금50": ("dv", 50), "거래대금100": ("dv", 100), "거래대금200": ("dv", 200)}, .0015, .0015,
                           {"1999~2009": ("1999-07", "2009-12"), "2010~2017.4": ("2010-01", "2017-04"), "2017.5~": ("2017-05", "2026-12"), "전체": ("1999-07", "2026-12")})
    save_res("us_long", N, R, months, T)


def main_kr2():
    m = Mkt("kr_y", "2017-04")
    er = {"~2021": ("2017-05", "2021-12"), "2022~": ("2022-01", "2026-12"), "전체": ("2017-05", "2026-12")}
    N, R, months, T = show("국내 거래대금", m, {"거래대금50": ("dv", 50), "거래대금100": ("dv", 100), "거래대금200": ("dv", 200), "시총100": ("mc", 100)}, .00115, .00315, er, sts=((1, 0), (1, 1)))
    save_res("kr_y", N, R, months, T)


ERAS = {"1999~2009": ("1999-07", "2009-12"), "2010~2017.4": ("2010-01", "2017-04"), "2017.5~": ("2017-05", "2026-12"), "전체": ("1999-07", "2026-12")}
MAIN = {"12개월 모멘텀": lambda f: f["m12_1"], "위험조정 모멘텀": lambda f: f["sharpe12"], "시장 뺀 모멘텀": lambda f: f["resid"], "추세(12·3개월)": lambda f: pct(f["m12_1"]) + pct(f["m3"])}


def main_final():
    m = Mkt("us_ylong", "1999-06"); months = months_of(m); M_ = np.array(months)
    pl = {t: set(m.pool(t, "dv", 100).tolist()) for t in m.M}
    ever = set().union(*pl.values())
    print("하루 3.5배·1/4 넘게 움직인 종목 중 거래대금 100위에 든 적 있는 것:")
    for c, x in m.jumps.items():
        if m.codes.index(c) in ever if c in m.codes else True:
            print("   ", c, x[:6])
    base, W0 = m.M, m.W
    F = {}
    res = {}
    for o in (0, 5, 10, 15, "W"):
        days = W0 if o == "W" else [min(d + o, len(m.dates) - 2) for d in base]
        days = sorted(set(days))
        for t in days:
            if t not in F:
                F[t] = price_feats(m, t)
        m.M, m.W = days, days
        N, R, T = grid(m, {"50": ("dv", 50), "100": ("dv", 100), "200": ("dv", 200)}, MAIN, F, .0015, .0015, RF, months, str(o), ks=(1, 2, 3, 4, 5, 8), freqs=("M",))
        for n, r, t_ in zip(N, R, T):
            res[(o, n[2], n[3], n[4], n[5], n[6])] = (r, t_)
    m.M, m.W = base, W0
    np.save(CD / "final.npy", {"months": months, "res": {k: v[0].astype(np.float32) for k, v in res.items()}}, allow_pickle=True)
    b = index_monthly(m, months)
    for e, (x, y) in ERAS.items():
        a = (M_ >= x) & (M_ <= y); print("   S&P500", e, brief(b[a]))
    for f in MAIN:
        for st, mf in ((1, 0), (1, 1), (0, 0), (0, 1)):
            print(f"== {f} · 종목 200일선 {st} · 시장(S&P500 200일선) {mf}   칸: 시대별 연수익/최대손실")
            for pn in ("50", "100", "200"):
                for o in (0, 5, 10, 15, "W"):
                    out = []
                    for k in (2, 3, 4, 5, 8):
                        r = res[(o, pn, f, k, st, mf)][0]
                        out.append(f"[{k}] " + " ".join("%4.0f/%4.0f" % tuple(100 * float(q[0]) for q in stat(r[None][:, (M_ >= x) & (M_ <= y)])) for x, y in ERAS.values()))
                    print("  ", pn.rjust(3), ("매주" if o == "W" else f"월+{o}일").ljust(6), " ".join(out))


def main_hot():
    """새 모듈로 같은 숫자가 나오는지 + 종목 목록 + 네이버 목록에 거래대금이 있는지"""
    from collector import hot, us
    logging.getLogger("club").setLevel(logging.INFO); logging.getLogger().setLevel(logging.INFO)
    js = us._js("/stock/exchange/NASDAQ/marketValue", params={"page": 1, "pageSize": 2})
    print(json.dumps(js["stocks"][0], ensure_ascii=False)[:2500])
    m = Mkt("us_ylong", "1999-06")
    ever = set()
    for t in sorted(set(m.M) | set(m.W)):
        ever |= set(m.pool(t, "dv", 100).tolist())
    L = sorted(m.codes[i] for i in ever)
    print("CODES", len(L), json.dumps(L, separators=(",", ":")))
    nm = dict(zip(m.codes, m.names))
    r = hot.run(None, data=(m.dates, m.I, m.codes, m.P, m.V), names=nm)
    r.pop("months"); r.pop("nav"); r.pop("spx_nav")
    print("RES", json.dumps(r, ensure_ascii=False))
    # 무작위로 골랐다면(거래대금 50위 안)
    mm = months_of(m); a = np.array([k >= "2017-05" for k in mm])
    g = np.random.default_rng(7); pl = [m.pool(t, "dv", 50) for t in m.M]
    I = np.stack([np.stack([p[g.choice(50, 3, replace=False)] for p in pl]) for _ in range(3000)])
    R = to_monthly(run_batch(m, m.M, I, np.full(I.shape, 1 / 3), .0015, .0015, RF)[0], month_of(m, m.M), mm)
    c, d = stat(R[:, a]); print("무작위 3종목(후보 50) 최근 10년: 가운데", round(np.median(c) * 100, 1), "상위 1%", round(np.quantile(c, .99) * 100, 1), "최고", round(c.max() * 100, 1), "40% 이상", int((c >= .4).sum()))


def all_feats_m(m):
    return {t: price_feats(m, t) for t in m.M}


def load_long():
    from collector import us
    global DAYS
    f = CD / "us_long.npz"
    if f.exists():
        return
    DAYS = 8200
    g = CD / "us.npz"; bak = CD / "us_bak.npz"
    g.rename(bak)
    try:
        build_us(); g.rename(f)
    finally:
        bak.rename(g)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        say("########", a)
        {"load": main_load, "load_us": lambda: (build_macro(), build_us()), "load_kr": build_kr, "us": main_us, "kr": main_kr, "lev": main_lev, "table": main_table, "detail": main_detail, "long": main_long, "load_long": load_long, "all": main_all, "load_yahoo": load_yahoo, "y": main_y, "table_kr": lambda: table("kr", "국내", ("시총100", "시총200", "시총400"), MOM), "load_long_y": load_long_y, "load_kr_y": load_kr_y, "eras": main_eras, "kr2": main_kr2, "final": main_final, "hot": main_hot}[a]()
