import sys, numpy as np
sys.path.insert(0, '.')
from pathlib import Path
from collector import backtest_day as B, daytrade as D, backtest_lev as LV
from collector.util import session
from collector import macro
dates, codes, (O,H,L,C,V), ks, kq = B.load_panel(None, cache=Path('.cache/ohlc.npz'))
T=C.shape[1]; yrs=[d[:4] for d in dates]; mon=np.array([d[:7] for d in dates])
t0=next(i for i,d in enumerate(dates) if d>='2015-07')
f=D.features(O,H,L,C,V); sig=D.signals(O,H,L,C,V,f)
rng=np.random.default_rng(7); ctrl=np.zeros_like(sig['breakout'])
with np.errstate(all='ignore'): liq=(f['tv']>=5e9)&(C>=1000)&(V>0)
for t in range(t0,T):
    c=np.where(liq[:,t])[0]
    if len(c): ctrl[rng.choice(c,min(10,len(c)),replace=False),t]=True
sig['random']=ctrl
def cl(r,t):   # 날짜별 평균의 t값
    d={}
    for x,k in zip(r,t):
        if np.isfinite(x): d.setdefault(int(k),[]).append(x)
    m=np.array([np.mean(v) for v in d.values()]); return m.mean()*100, m.mean()/(m.std(ddof=1)/len(m)**.5), len(m)
tax=np.array([B.tax_rate(int(y)) for y in yrs])
for k,s in sig.items():
    i,t=np.nonzero(s[:,t0:]); t=t+t0
    m=t+1<T; i,t=i[m],t[m]
    a=mon[t]<='2021-12'
    with np.errstate(all='ignore'):
        on=O[i,t+1]/C[i,t]-1; on[(V[i,t+1]<=0)]=np.nan
        nolock=f['chg'][i,t]<0.29
        idr=C[i,t+1]/O[i,t+1]-1; idr[(V[i,t+1]<=0)]=np.nan
    n1=on[nolock]-(2*(D.COMMISSION+.001)+tax[t[nolock]])
    fmt=lambda r,tt:'%.2f%% (t %.1f, %d일)'%cl(r,tt)
    print('ON',k,'밤사이 전체',fmt(on[nolock],t[nolock]),'설계',fmt(on[nolock&a],t[nolock&a]),'검증',fmt(on[nolock&~a],t[nolock&~a]),'| 비용뺀',fmt(n1,t[nolock]),'| 장중',fmt(idr,t))
    out=[]
    for h in (1,2,3,5,10,20,40,60):
        ok=t+h<T; r=np.full(len(t),np.nan)
        e=O[i[ok],t[ok]+1]; x=C[i[ok],t[ok]+h]
        good=(V[i[ok],t[ok]+1]>0)&(e>0)&(e<C[i[ok],t[ok]]*1.29)
        z=np.where(good,x/e-1,np.nan); r[ok]=z
        out.append('%d일 %.2f/%.2f(%.1f)'%(h,cl(r[a],t[a])[0],cl(r[~a],t[~a])[0],cl(r,t)[1]))
    print('  HOLD(비용전, 설계/검증, t)',' '.join(out))
# 가정 민감도
for k in ('breakout','pullback','bounce','limitup','random'):
    i,t=np.nonzero(sig[k][:,t0:]); t=t+t0
    en,xd,xp,st=D.trades(i,t,O,H,L,C,V); ok=st==0
    g=xp[ok]/en[ok]-1; ty=tax[xd[ok]]
    base=g-(2*(D.COMMISSION+D.SLIPPAGE)+ty); noslip=g-(2*D.COMMISSION+ty)
    # 같은 날 둘 다 닿으면 익절로
    both=[]
    for ii,tt,e,x,d in zip(i[ok],t[ok],en[ok],xp[ok],xd[ok]):
        both.append(e*1.10 if abs(x-e*.95)<1e-3*e and H[ii,d]>=e*1.10 else x)
    opt=np.array(both)/en[ok]-1-(2*D.COMMISSION+ty)
    print('SENS',k,'기본 %.2f 슬리피지0 %.2f 익절우선+슬리피지0 %.2f 비용전 %.2f'%tuple(np.nanmean(v)*100 for v in (base,noslip,opt,g)))
# 레버리지 최근 구간과 현재 신호
import json
r=LV.run(None); print('NOW',r['now'],{k:(v.get('switches_per_year'),v.get('in_market')) for k,v in r['variants'].items()})
