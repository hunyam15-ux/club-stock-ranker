"""초고위험형: 한 번의 급등으로 순위에 오른 종목·변동성이 큰 종목을 어떻게 다룰지 비교(임시)"""
import inspect, json, os, sys, time
from multiprocessing import Pool
import numpy as np
from collector import hot
z = np.load(sys.argv[1] if len(sys.argv) > 1 else '.cache/px/hot_v2.npz', allow_pickle=True)
D, I, C, P, V = list(z['D']), z['I'], list(z['C']), z['P'], z['V']; T = len(D)
src = inspect.getsource(hot.simulate).replace('def simulate(', 'def simw(').replace('new = {i: tot * w[j] for j, i in enumerate(val)}', 'new = {i: tot * x for i, x in zip(val, WF[0](t - 1, val, w))}')
assert 'WF[0]' in src
G = dict(hot.__dict__); WF = [None]; G['WF'] = WF; exec(src, G); simw = G['simw']
RT = np.full_like(P, np.nan); RT[:, 1:] = P[:, 1:] / P[:, :-1] - 1

def vol(i, t, n): return float(np.nanstd(RT[i, t - n + 1:t + 1])) * 252 ** .5
def rankw(t, L, w): return list(w[:len(L)])
def equal(t, L, w): return [1 / len(w)] * len(L)
def inv(n):
    def f(t, L, w):
        x = np.array([1 / max(vol(i, t, n), .1) for i in L]); return list(x / x.sum() * len(L) / len(w))
    return f
def rinv(n):
    def f(t, L, w):
        x = np.array([w[j] / max(vol(i, t, n), .1) for j, i in enumerate(L)]); return list(x / x.sum() * sum(w[:len(L)]))
    return f
def capv(n, cap):          # 비중 = 순위 비중, 다만 변동성이 cap 을 넘으면 그만큼 줄이고 나머지는 현금
    def f(t, L, w): return [w[j] * min(1, cap / max(vol(i, t, n), .1)) for j, i in enumerate(L)]
    return f
def third(n, cap):         # 변동성이 cap 을 넘는 종목은 가장 작은 자리(20%)로
    def f(t, L, w):
        o = sorted(range(len(L)), key=lambda j: (vol(L[j], t, n) > cap, j)); x = [0] * len(L)
        for k, j in enumerate(o): x[j] = w[k]
        return x
    return f
WS = {'50·30·20': rankw, '똑같이': equal, '변동성 반비례60': inv(60), '변동성 반비례250': inv(250), '순위×변동성60': rinv(60), '순위×변동성250': rinv(250),
      '변동성 80%까지만(60)': capv(60, .8), '변동성 100%까지만(250)': capv(250, 1.0), '흔들리면 20%자리(250,100%)': third(250, 1.0), '흔들리면 20%자리(250,120%)': third(250, 1.2)}

class Rk(hot.Ranker):
    def __init__(s, P, V, bad=None, nojump=False): super().__init__(P, V); s.bad, s.nojump = bad, nojump
    def rank(s, t, n=50, looks=hot.LOOKS, skip=hot.SKIP):
        k = (t, n, looks, skip)
        if k in s.memo: return s.memo[k]
        if s.nojump:       # 가장 큰 하루 상승을 뺀 상승률로 줄 세우기
            top = s.pool(t, n); q = np.zeros(len(top))
            for a in looks:
                g = np.nan_to_num(P[top, t - skip] / P[top, t - a], nan=1e-9)
                mx = np.nan_to_num(np.nanmax(RT[top, t - a + 1:t - skip + 1], axis=1), nan=0); g = g / (1 + np.maximum(mx, 0))
                r = np.empty(len(top)); r[np.argsort(-g)] = np.arange(len(top)); q += r
            up = P[top, t] >= P[top, t - 199:t + 1].mean(axis=1)
            L = [(int(top[i]), bool(up[i])) for i in np.argsort(q, kind='stable')]
        else: L = list(super().rank(t, n, looks, skip))
        if s.bad: L = [(i, up) for i, up in L if not s.bad(i, t)]
        s.memo[k] = L; return L
def jump(x, n=250): return lambda i, t: np.nanmax(RT[i, t - n + 1:t + 1]) >= x
def hv(x, n=250): return lambda i, t: vol(i, t, n) >= x
def gap(x): return lambda i, t: P[i, t] / P[i, t - 199:t + 1].mean() - 1 >= x
RS = {'그대로': dict(), '하루 30%↑ 급등 제외': dict(bad=jump(.3)), '하루 40%↑ 급등 제외': dict(bad=jump(.4)), '하루 50%↑ 급등 제외': dict(bad=jump(.5)), '하루 100%↑ 급등 제외': dict(bad=jump(1.)),
      '급등 하루 빼고 순위': dict(nojump=True), '변동성 100%↑ 제외': dict(bad=hv(1.)), '변동성 120%↑ 제외': dict(bad=hv(1.2)), '변동성 150%↑ 제외': dict(bad=hv(1.5)),
      '200일선 60%↑ 제외': dict(bad=gap(.6)), '200일선 100%↑ 제외': dict(bad=gap(1.))}
JOBS = [(r, '50·30·20') for r in RS] + [('그대로', w) for w in WS if w != '50·30·20'] + [('급등 하루 빼고 순위', w) for w in ('순위×변동성250', '변동성 반비례250', '흔들리면 20%자리(250,100%)')]
t0 = next(i for i in range(T) if D[i] >= '1999-06-30'); r0 = next(i for i in range(T) if D[i] >= '2017-05')
CH = [hot.check_days(D, w) for w in range(5)]

def one(job):
    rn, wn = job; R = Rk(P, V, **RS[rn]); WF[0] = WS[wn]; X = []
    for po in (40, 50, 60):
        for c in CH:
            nav, tn, tr, _ = simw(R, c, r0, pool=po); DD = D[r0:]; a = hot.summary(nav, DD); y = hot.years(nav, DD)
            no20 = (np.prod([1 + v / 100 for k, v in y.items() if k != '2020']) ** (1 / ((len(nav) - 1) / 252 - 1)) - 1) * 100
            h1 = hot.summary(*hot.cut(nav, DD, '2017-05', '2021-12'))['cagr']; h2 = hot.summary(*hot.cut(nav, DD, '2022-01', '2999'))['cagr']
            nb, _, _, _ = simw(R, c, t0, r0, pool=po); b = hot.summary(nb, D[t0:r0])
            X.append((a['cagr'], a['mdd'], b['cagr'], b['mdd'], no20, h1, h2, tn))
    X = np.array(X); m = np.median(X, axis=0)
    return f"{rn:22s} {wn:24s} 17~ {m[0]:5.1f} ({X[:,0].min():.1f}~{X[:,0].max():.1f}) 손실 {m[1]:6.1f} | 99~17 {m[2]:5.1f} ({X[:,2].min():.1f}~{X[:,2].max():.1f}) 손실 {m[3]:6.1f} | 20년빼고 {m[4]:5.1f} | 전반 {m[5]:5.1f} 후반 {m[6]:5.1f} | 회전 {m[7]:.1f}"
if __name__ == '__main__':
    t_ = time.time()
    with Pool(os.cpu_count()) as p:
        for x in p.imap(one, JOBS): print('W', x, flush=True)
    # 지금 순위에서: 종목별 변동성·가장 큰 하루
    R = Rk(P, V); R2 = Rk(P, V, nojump=True); t = T - 1
    for nm, r in (('그대로', R), ('급등 하루 빼고', R2)): print('N', D[t], nm, [(C[i], up, round(vol(i, t, 250), 2), round(float(np.nanmax(RT[i, t-249:t+1])), 2)) for i, up in r.rank(t)[:12]])
    print('초', round(time.time() - t_))
