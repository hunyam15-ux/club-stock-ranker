"""초고위험형: 변동성 상한의 주변 확인 + 최종 규칙을 흔든 분포(임시)"""
import json, os, sys, time
from multiprocessing import Pool
import numpy as np
from collector import hot
z = np.load(sys.argv[1] if len(sys.argv) > 1 else '.cache/px/hot_v2.npz', allow_pickle=True)
D, I, C, P, V = [str(x) for x in z['D']], z['I'], [str(x) for x in z['C']], z['P'], z['V']; T = len(D); t_ = time.time()
t0 = next(i for i in range(T) if D[i] >= '1999-06-30'); r0 = next(i for i in range(T) if D[i] >= '2017-05')
CH = [hot.check_days(D, w) for w in range(5)]; R = hot.Ranker(P, V)
def res(k, o):
    nav, tn, tr, _ = hot.simulate(R, CH[o], r0, **k); DD = D[r0:]; a = hot.summary(nav, DD); y = hot.years(nav, DD)
    no20 = (np.prod([1 + v / 100 for q, v in y.items() if q != '2020']) ** (1 / ((len(nav) - 1) / 252 - 1)) - 1) * 100
    nb = hot.simulate(R, CH[o], t0, r0, **k)[0]; b = hot.summary(nb, D[t0:r0])
    return a['cagr'], a['mdd'], b['cagr'], b['mdd'], no20, hot.summary(*hot.cut(nav, DD, '2017-05', '2021-12'))['cagr'], hot.summary(*hot.cut(nav, DD, '2022-01', '2999'))['cagr'], tn
def one(j):
    nm, k = j; X = np.array([res({**k, 'pool': po}, o) for po in (40, 50, 60) for o in range(5)]); m = np.median(X, axis=0)
    return f"{nm:22s} 17~ {m[0]:5.1f} ({X[:,0].min():.1f}~{X[:,0].max():.1f}) 손실 {m[1]:6.1f} | 99~17 {m[2]:5.1f} ({X[:,2].min():.1f}~{X[:,2].max():.1f}) 손실 {m[3]:6.1f} | 20년빼고 {m[4]:5.1f} | 전반 {m[5]:5.1f} 후반 {m[6]:5.1f} | 회전 {m[7]:.1f}"
J = [('상한 없음', dict(vcap=None))] + [(f'{n}일 {int(c*100)}%', dict(vcap=c, vn=n)) for n in (60, 120, 250) for c in (.5, .6, .8, 1., 1.2, 1.5)]
J += [(f'손절 {s} 상한 100%', dict(stop=s)) for s in (None, .1, .15, .25, .3)] + [(f'보유 {k}위 상한 100%', dict(keep=k)) for k in (3, 4, 6, 8)] + [('똑같이 상한 100%', dict(w=(1/3, 1/3, 1/3)))]
A = hot.LOOKS
NB = [(lk, sk, H, x, po, c, o) for lk in (A, (210, 231, 251), (189, 251)) for sk in (10, 20) for H in (4, 5, 6) for x in (.15, .2, .25, .3) for po in (40, 50, 60) for c in (.8, 1., 1.2) for o in range(5)]
NB.sort(key=lambda q: (q[0], q[1], q[4]))
def nb(q):
    lk, sk, H, x, po, c, o = q; k = dict(looks=lk, skip=sk, keep=H, stop=x, pool=po, vcap=c)
    a = hot.summary(hot.simulate(R, CH[o], r0, **k)[0], D[r0:]); b = hot.summary(hot.simulate(R, CH[o], t0, r0, **k)[0], D[t0:r0])
    return a['cagr'], a['mdd'], b['cagr'], b['mdd']
if __name__ == '__main__':
    with Pool(os.cpu_count()) as p:
        for x in p.imap(one, J): print('W', x, flush=True)
        if len(C) > 200:
            X = np.array(p.map(nb, NB, chunksize=15)); q = lambda j: [round(float(v), 1) for v in np.percentile(X[:, j], (0, 10, 25, 50, 75, 90, 100))]
            print('W 새 규칙 주변', len(X), '17~', q(0), '손실', q(1), '99~17', q(2), '손실', q(3), '40%↑', round(float(np.mean(X[:, 0] >= 40)) * 100))
    r = hot.run(None, data=(D, I, C, P, V))
    print('W 요약', json.dumps({k: v for k, v in r.items() if k not in ('months', 'nav', 'spx_nav', 'spx_years', 'table')}, ensure_ascii=False))
    for x in r['table']: print('W 표', x)
    print('W 초', round(time.time() - t_))
