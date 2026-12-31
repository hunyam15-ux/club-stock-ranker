"""초고위험형 규칙 비교(임시). 모든 신호는 그날 종가까지, 매매는 다음 거래일 종가, 비용 편도 0.15%"""
import sys, time, os, itertools
from pathlib import Path
import numpy as np
from collector import hot

C = Path('.cache/px'); C.mkdir(parents=True, exist_ok=True)
F = C / 'hot_v2.npz'
def load():
    if F.exists():
        z = np.load(F, allow_pickle=True)
        return list(z['D']), z['I'], list(z['C']), z['P'], z['V']
    from datetime import datetime
    from zoneinfo import ZoneInfo
    want = hot.load_codes()
    d = hot.fetch(want, hot.START, before=datetime.now(ZoneInfo('America/New_York')).strftime('%Y-%m-%d'))
    print('받음', len(d[2]), '/', len(want), sorted(set(want) - set(d[2])))
    np.savez_compressed(F, D=np.array(d[0]), I=d[1], C=np.array(d[2]), P=d[3], V=d[4])
    return d

D, I, codes, P, V = load()
T = len(D); n = len(codes)
print('자료', D[0], D[-1], n, '종목', T, '일')
dv = np.cumsum(np.nan_to_num(P * V), axis=1)
CS = np.cumsum(np.nan_to_num(P), axis=1)
ret = np.zeros_like(P); ret[:, 1:] = np.nan_to_num(P[:, 1:] / P[:, :-1] - 1)
COST = 0.0015
rf = 1.025 ** (1 / 252) - 1
first = hot.LOOK + 2
T0 = next(i for i in range(T) if D[i] >= '1999-06-30' and i >= first)
A17 = next(i for i in range(T) if D[i] >= '2017-05-01')
A22 = next(i for i in range(T) if D[i] >= '2022-01-01')

def ma(t, w):
    return (CS[:, t] - (CS[:, t - w] if t >= w else 0)) / w

def pool_at(t, pool, look=251):
    ok = ~np.isnan(P[:, t - look]) & ~np.isnan(P[:, t])
    x = np.where(ok, dv[:, t] - dv[:, t - 60], -1.0)
    top = np.argsort(-x)[:pool]
    return top[x[top] > 0]

def rk(x):
    r = np.empty(len(x)); r[np.argsort(-x)] = np.arange(len(x)); return r

def score(kind, idx, t):
    m = lambda a, b=20: P[idx, t - b] / P[idx, t - a] - 1
    if kind == '12-1': return m(251)
    if kind == '12-0': return m(251, 0)
    if kind == '6-1': return m(126)
    if kind == '9-1': return m(189)
    if kind == '12·6': return -(rk(m(251)) + rk(m(126)))
    if kind == '12·6·3': return -(rk(m(251)) + rk(m(126)) + rk(m(63, 0)))
    if kind == '위험조정': return m(251) / (ret[idx, t - 250:t + 1].std(axis=1) + 1e-9)
    raise KeyError(kind)

ORD = {}
def order(kind='12-1', pool=50):
    k = (kind, pool)
    if k not in ORD:
        o = [None] * T
        for t in range(T0, T):
            idx = pool_at(t, pool)
            s = score(kind, idx, t)
            o[t] = idx[np.argsort(-s, kind='stable')]
        ORD[k] = o
    return ORD[k]

M200 = np.full((n, T), np.nan); M50 = np.full((n, T), np.nan); M100 = np.full((n, T), np.nan)
for t in range(T):
    if t >= 199: M200[:, t] = ma(t, 200)
    if t >= 99: M100[:, t] = ma(t, 100)
    if t >= 49: M50[:, t] = ma(t, 50)
UP = np.nan_to_num(P) >= np.nan_to_num(M200, nan=np.inf)
UP50 = np.nan_to_num(P) >= np.nan_to_num(M50, nan=np.inf)
UP100 = np.nan_to_num(P) >= np.nan_to_num(M100, nan=np.inf)
SM = np.array([I[max(0, t - 199):t + 1].mean() for t in range(T)]); MKT = I >= SM

def sim(sig, t0=T0, t1=T, K=3, H=3, kind='12-1', pool=50, w='eq', entry=UP, stay=UP, stop=None, trail=None, mkt=False, cost=COST, lag=1, detail=False):
    """sig: 확인하는 날(불리언). H: 순위가 H 안에 있는 동안 보유. w: eq=확인날마다 같은 비중, chg=종목이 바뀔 때만 같은 비중, drift=바뀐 자리만, rank=50·30·20, iv=변동성 반비례"""
    O = order(kind, pool)
    nav = np.ones(t1 - t0); hold = {}; cash = 1.0; turn = 0.0; ntr = 0
    ent = {}; peak = {}; pend = None; log = []
    for t in range(t0, t1):
        if t > t0:
            for i in hold: hold[i] *= 1 + ret[i, t]
            cash *= 1 + rf
        tot = cash + sum(hold.values())
        if pend is not None and t == pend[0]:
            tgt, vac = pend[1], pend[2]; pend = None
            if w == 'drift':
                sells = [i for i in hold if i not in tgt]; new = [i for i in tgt if i not in hold]
                c0 = cash
                for i in sells: c0 += hold[i] * (1 - cost)
                tr = sum(hold[i] for i in sells)
                h2 = {i: hold[i] for i in hold if i in tgt}
                seats = K - len(h2)
                if new:
                    each = c0 / seats
                    for i in new: h2[i] = each * (1 - cost); c0 -= each; tr += each
                hold, cash = h2, c0
            else:
                if w in ('rank', 'rchg'):
                    q = {1: [1.0], 2: [0.6, 0.4], 3: [0.5, 0.3, 0.2], 4: [0.4, 0.3, 0.2, 0.1], 5: [.35, .25, .2, .12, .08]}[K]; W = {i: q[j] for j, i in enumerate(tgt)}
                elif w == 'iv':
                    v = np.array([ret[i, t - 60:t].std() + 1e-9 for i in tgt]); x = (1 / v) / (1 / v).sum() * len(tgt) / K if len(tgt) else []
                    W = {i: x[j] for j, i in enumerate(tgt)}
                else: W = {i: 1 / K for i in tgt}
                h2 = {i: tot * W[i] for i in tgt}
                tr = sum(abs(h2.get(i, 0) - hold.get(i, 0)) for i in set(h2) | set(hold))
                cash = tot - sum(h2.values()) - tr * cost
                hold = h2
            for i in list(ent):
                if i not in hold:
                    if detail: log.append((ent[i][0], t, i, P[i, t] / ent[i][1] - 1))
                    ent.pop(i); peak.pop(i, None)
            for i in hold:
                if i not in ent: ent[i] = (t, P[i, t]); peak[i] = P[i, t]; ntr += 1
            tot = cash + sum(hold.values()); turn += tr / tot / 2
        nav[t - t0] = tot
        if t + lag >= t1: continue
        for i in hold: peak[i] = max(peak[i], P[i, t])
        hit = set()
        if stop: hit |= {i for i in hold if P[i, t] / ent[i][1] - 1 <= -stop}
        if trail: hit |= {i for i in hold if P[i, t] / peak[i] - 1 <= -trail}
        if sig[t]:
            o = O[t]; pos = {int(i): r for r, i in enumerate(o)}
            keep = [i for i in hold if pos.get(i, 999) < H and stay[i, t] and i not in hit] if H > 0 else []
            if mkt and not MKT[t]: tgt = []
            else:
                keep = sorted(keep, key=lambda i: pos[i])[:K]
                tgt = keep + [int(i) for i in o if entry[i, t] and int(i) not in keep and int(i) not in hit][:K - len(keep)]
                if w in ('rank', 'rchg'): tgt = sorted(tgt, key=lambda i: pos[i])
            if set(tgt) != set(hold) or w in ('eq', 'rank', 'iv'): pend = (t + lag, tgt, None)
        elif hit: pend = (t + lag, [i for i in hold if i not in hit], None)
    y = (t1 - t0 - 1) / 252
    if detail: return nav, turn / y, ntr / y, log, hold
    return nav, turn / y, ntr / y

def st(nav):
    y = (len(nav) - 1) / 252; pk = np.maximum.accumulate(nav)
    return (nav[-1] / nav[0]) ** (1 / y) * 100 - 100, (nav / pk - 1).min() * 100

me = [i for i in range(T - 1) if D[i][:7] != D[i + 1][:7]]
def sg_month(o):
    s = np.zeros(T, bool)
    for d in me:
        if d + o < T: s[d + o] = True
    return s
def sg_week(o):
    from datetime import date
    wd = np.array([date.fromisoformat(d).weekday() for d in D]); s = np.zeros(T, bool)
    wk = {}
    for i, d in enumerate(D): wk.setdefault(date.fromisoformat(d).isocalendar()[:2], []).append(i)
    for v in wk.values():
        c = [i for i in v if wd[i] <= o]; s[(c or v[:1])[-1]] = True
    return s
MS = [sg_month(o) for o in range(0, 21, 2)]
WS = [sg_week(o) for o in range(5)]
def daily(o): s = np.ones(T, bool); return s

def table(name, sigs, starts=(0,), show=True, **k):
    """시작·확인 날짜를 바꿔 가며: 2017-05~, 1999~2017-04, 2017-05~2021, 2022~ 의 가운데 값(최소~최대)"""
    R = []
    for s in sigs:
        for o in starts:
            a = sim(s, A17 + o, T, **k); b = sim(s, T0 + o, A17, **k)
            c = a[0]; x = c[:A22 - A17 - o + 1]; z = c[A22 - A17 - o:]
            R.append((*st(c), *st(b[0]), st(x)[0], st(z)[0], a[1], a[2]))
    R = np.array(R); m = np.median(R, axis=0)
    if show: print(f"{name:<34}| 17~ {m[0]:5.1f} ({R[:,0].min():5.1f}~{R[:,0].max():5.1f}) 손실 {m[1]:6.1f} (최악 {R[:,1].min():6.1f}) | 99~17 {m[2]:5.1f} ({R[:,2].min():5.1f}~{R[:,2].max():5.1f}) 손실 {m[3]:6.1f} | 앞 {m[4]:5.1f} 뒤 {m[5]:5.1f} | 회전 {m[6]:4.1f} 매수 {m[7]:4.1f}/년 n={len(R)}", flush=True)
    return R

if __name__ == '__main__':
    t_ = time.time(); step = sys.argv[1] if len(sys.argv) > 1 else 'a'
    if step == 'a':
        nv = sim(sg_month(0), T0, T)[0]; print('기준 재현(월말, 전체):', [round(x, 1) for x in st(nv)], '2017-05~:', [round(x, 1) for x in st(nv[A17 - T0 - 1:])], round(time.time() - t_, 1), '초')
        table('월1회 · 3위 안 · 같은 비중(지금)', MS)
        for H in (5, 8, 10, 15, 20): table(f'월1회 · {H}위 안이면 보유', MS, H=H)
        for H in (3, 5, 8, 10, 15, 20):
            for w in ('chg', 'drift'): table(f'매주 · {H}위 안 · {w}', WS, H=H, w=w)
        DS = [daily(0)]; ST = range(0, 60, 6)
        for H in (3, 5, 8, 10, 15, 20):
            for w in ('chg', 'drift'): table(f'매일 · {H}위 안 · {w}', DS, ST, H=H, w=w)
        print(round(time.time() - t_), '초')
    if step == 'b':
        DS = [daily(0)]; ST = range(0, 60, 6)
        for kd in ('12-1', '12-0', '9-1', '6-1', '12·6', '12·6·3', '위험조정'):
            table(f'{kd} · 월1회 3위', MS, kind=kd)
            table(f'{kd} · 매주 10위 보유 chg', WS, kind=kd, H=10, w='chg')
            table(f'{kd} · 매일 10위 보유 chg', DS, ST, kind=kd, H=10, w='chg')
        print(round(time.time() - t_), '초')
    if step == 'c':
        for K in (1, 2, 4, 5): table(f'매주 10위 chg · {K}종목', WS, K=K, H=10, w='chg')
        for w in ('eq', 'rank', 'iv', 'drift'): table(f'매주 10위 · 비중 {w}', WS, H=10, w=w)
        for nm, k in (('100일선 이탈 매도', dict(stay=UP100)), ('50일선 이탈 매도', dict(stay=UP50)), ('50일선 위만 매수', dict(entry=UP & UP50)), ('200일선 안 봄', dict(entry=np.ones_like(UP), stay=np.ones_like(UP)))):
            table(f'매주 10위 chg · {nm}', WS, H=10, w='chg', **k)
        for x in (.15, .2, .25, .3, .4): table(f'매주 10위 chg · 고점 대비 -{x*100:.0f}% 매도', WS, H=10, w='chg', trail=x)
        for x in (.1, .15, .2, .25, .3): table(f'매주 10위 chg · 산 값 -{x*100:.0f}% 손절', WS, H=10, w='chg', stop=x)
        table('매주 10위 chg · S&P500 200일선 아래면 현금', WS, H=10, w='chg', mkt=True)
        for po in (30, 40, 75, 100): table(f'매주 10위 chg · 후보 {po}', WS, H=10, w='chg', pool=po)
        for x in (.15, .2, .25, .3): table(f'월1회 3위 · 고점 대비 -{x*100:.0f}% 매도', MS, trail=x)
        for x in (.1, .15, .2, .25): table(f'월1회 3위 · 산 값 -{x*100:.0f}% 손절', MS, stop=x)
        print(round(time.time() - t_), '초')
    if step == 'd':
        for lag in (1, 2, 3, 6, 11, 16): table(f'월1회 3위 · 고른 지 {lag}거래일 뒤에 매수', MS, lag=lag)
        O = order(); 
        for nm, a, b in (('1999-07~2017-04', T0, A17), ('2017-05~', A17, T)):
            for h in (5, 10, 21, 63):
                R = {}
                for t in range(a, b - h - 1):
                    for r, i in enumerate(O[t][:20]):
                        if UP[i, t]: R.setdefault(r + 1, []).append(P[i, t + 1 + h] / P[i, t + 1] - 1)
                bench = np.mean([I[t + 1 + h] / I[t + 1] - 1 for t in range(a, b - h - 1)])
                g = lambda lo, hi: np.concatenate([R.get(r, []) for r in range(lo, hi + 1)])
                x = g(1, 3)
                print(f"{nm} 산 뒤 {h}일 | 1위 {np.mean(R[1])*100:5.1f} 2위 {np.mean(R[2])*100:5.1f} 3위 {np.mean(R[3])*100:5.1f} 4~5위 {g(4,5).mean()*100:5.1f} 6~10위 {g(6,10).mean()*100:5.1f} 11~20위 {g(11,20).mean()*100:5.1f} | S&P500 {bench*100:4.1f} | 1~3위: 오른 비율 {np.mean(x>0)*100:4.1f}% 가운데 {np.median(x)*100:5.1f} 오른 경우 평균 {x[x>0].mean()*100:5.1f} 내린 경우 평균 {x[x<=0].mean()*100:5.1f} 하위10% {np.percentile(x,10)*100:5.1f} 상위10% {np.percentile(x,90)*100:5.1f} 최악 {x.min()*100:5.1f}", flush=True)
        print(round(time.time() - t_), '초')
    if step == 'e':
        from multiprocessing import Pool
        SC, PO = ('12-1', '위험조정', '9-1', '12-0'), (40, 50, 60)
        for a in SC:
            for b in PO: order(a, b)
        print('순위 준비', round(time.time() - t_), '초', flush=True)
        ONES = np.ones_like(UP); EX = {'안 봄': ONES, '200일': UP, '100일': UP100, '50일': UP50}
        grid = [(sc, ex, w, K, H) for sc in SC for ex in EX for w in ('chg', 'rchg') for K in (2, 3, 4) for H in (5, 8, 10, 15)]
        def one(g):
            sc, ex, w, K, H = g; A, B, M = [], [], []
            for po in PO:
                for s_ in WS:
                    k = dict(kind=sc, pool=po, stay=EX[ex], w=w, K=K, H=H)
                    x = sim(s_, A17, T, **k)[0]; y = sim(s_, T0, A17, **k)[0]
                    a, m = st(x); b, m2 = st(y); A.append((a, m, st(x[:A22 - A17 + 1])[0], st(x[A22 - A17:])[0])); B.append((b, m2))
            A, B = np.array(A), np.array(B)
            return (*np.median(A, axis=0), *np.median(B, axis=0), A[:, 0].min(), A[:, 0].max(), np.percentile(A[:, 0], 20), np.percentile(B[:, 0], 20))
        globals()['one'] = one
        with Pool(os.cpu_count()) as p: R = np.array(p.map(one, grid, chunksize=4))
        print('조합', len(grid), round(time.time() - t_), '초')
        print('항목별 평균 효과(다른 조건을 모두 바꿔 가며 평균) — 17~ 연수익·손실 / 앞·뒤 / 99~17 연수익·손실')
        for j, nm in enumerate(('점수', '매도 평균선', '비중', '종목 수', '보유 순위')):
            for v in dict.fromkeys(g[j] for g in grid):
                q = np.array([g[j] == v for g in grid]); m = R[q].mean(axis=0)
                print(f"  {nm} {str(v):<6} 17~ {m[0]:5.1f} 손실 {m[1]:6.1f} | 앞 {m[2]:5.1f} 뒤 {m[3]:5.1f} | 99~17 {m[4]:5.1f} 손실 {m[5]:6.1f}")
        c = np.corrcoef(np.argsort(np.argsort(R[:, 4])), np.argsort(np.argsort(R[:, 0])))[0, 1]; c2 = np.corrcoef(np.argsort(np.argsort(R[:, 2])), np.argsort(np.argsort(R[:, 3])))[0, 1]
        print('순위 상관: 99~17 성적 ↔ 17~ 성적', round(c, 2), '· 앞 절반 ↔ 뒤 절반', round(c2, 2))
        show = lambda ix: [print('   ', grid[i], ' '.join(f'{v:6.1f}' for v in R[i])) for i in ix]
        print('99~17 상위 12개(열: 17~ 연수익·손실·앞·뒤·99~17 연수익·손실·17~ 최소·최대·하위20%·99~17 하위20%)'); show(np.argsort(-R[:, 4])[:12])
        print('17~ 상위 12개'); show(np.argsort(-R[:, 0])[:12])
        z = lambda v: (v - v.mean()) / v.std(); both = z(R[:, 0]) + z(R[:, 4]); print('두 기간 합산 상위 15개'); show(np.argsort(-both)[:15])
        i0 = grid.index(('12-1', '200일', 'chg', 3, 10)); print('기준'); show([i0])
        print(round(time.time() - t_), '초')
