import sys,json,yaml,urllib.request
sys.path.insert(0,'.')
from collector import us
cfg=yaml.safe_load(open('config/scoring.yaml'))
L=us.pick_universe(us.fetch_listing(),50)
for c in ('SNDK','ANT','MU','NVDA','PLTR'):
    x=[u for u in L if u['code']==c]
    if not x: print(c,'목록에 없음'); continue
    r=us.derive(us.fetch_one(x[0]),0.1); d=r.get('_daily') or []
    print(c,{k:r.get(k) for k in ('name','price','mcap_usd','per','pbr','eps','bps','consensus','cons_low','cons_high','rev_g','q_rev_g','ni_g','q_g','roe','roa','margin','mom','ret_3m','ret_12m','vol_annual','ok','err')})
    print('  fin',r.get('fin')); print('  q',r.get('q')); print('  n',len(d),[(a[0],a[4]) for a in d[::20]],d[-3:])
def g(u,h={}):
    H={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36","Accept":"application/json, text/plain, */*","Accept-Language":"en-US,en;q=0.9",**h}
    try: return urllib.request.urlopen(urllib.request.Request(u,headers=H),timeout=20).read().decode()[:1800]
    except Exception as e: return "ERR "+str(e)
for c in ("ANT","MU","SNDK","LLY"):
    print("NQ",c,g(f"https://api.nasdaq.com/api/analyst/{c}/earnings-forecast"))
print("NQR",g("https://api.nasdaq.com/api/analyst/ANT/estimate-momentum"))
print("YTS",g("https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/MU?type=trailingPegRatio,quarterlyForwardPeRatio,trailingTotalRevenue&period1=1700000000&period2=1800000000"))
