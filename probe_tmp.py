"""새 초고위험형 규칙: 실제 자료로 백테스트 + 조건을 흔든 분포 + 지금 살 종목(임시)"""
import json, logging, os, sys, time
from multiprocessing import Pool
import numpy as np
logging.basicConfig(level=logging.INFO, format='%(message)s')
from collector import hot, us
z = np.load('.cache/px/hot_v2.npz', allow_pickle=True); data = (list(z['D']), z['I'], list(z['C']), z['P'], z['V'])
D, I, C, P, V = data; t_ = time.time()
r = hot.run(None, data=data); print('걸린 시간', round(time.time() - t_))
print('요약', json.dumps({k: v for k, v in r.items() if k not in ('months', 'nav', 'spx_nav', 'spx_years', 'table')}, ensure_ascii=False))
for x in r['table']: print('표', x)
R = hot.Ranker(P, V); T = len(D)
t0 = next(i for i in range(T) if D[i] >= '1999-06-30'); r0 = next(i for i in range(T) if D[i] >= '2017-05')
CH = [hot.check_days(D, w) for w in range(5)]
A = hot.LOOKS
NB = [(lk, sk, H, x, po, o) for lk in (A, (210, 231, 251), (189, 251)) for sk in (10, 20) for H in (4, 5, 6) for x in (.15, .2, .25, .3) for po in (40, 50, 60) for o in range(5)]
def nb(q):
    lk, sk, H, x, po, o = q; k = dict(looks=lk, skip=sk, keep=H, stop=x, pool=po)
    a = hot.summary(hot.simulate(R, CH[o], r0, **k)[0], D[r0:]); b = hot.summary(hot.simulate(R, CH[o], t0, r0, **k)[0], D[t0:r0])
    return a['cagr'], a['mdd'], b['cagr'], b['mdd']
NB.sort(key=lambda q: (q[0], q[1], q[4]))
with Pool(os.cpu_count()) as p: X = np.array(p.map(nb, NB, chunksize=15))
q = lambda j: [round(float(v), 1) for v in np.percentile(X[:, j], (0, 10, 25, 50, 75, 90, 100))]
print('새 규칙 주변', len(X), '17~', q(0), '손실', q(1), '99~17', q(2), '손실', q(3), '40%↑', round(float(np.mean(X[:, 0] >= 40)) * 100), '1~3번째 요일 제외 없음', round(time.time() - t_))
h = hot.current(us.fetch_listing(12)); print('지금', json.dumps(h, ensure_ascii=False))
