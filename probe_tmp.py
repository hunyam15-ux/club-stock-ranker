import json, re, sys
sys.path.insert(0, '.')
from collector.util import session, get
from collector import market, macro, us
s = session()
def show(tag, u, n=900, enc=None, **kw):
    try:
        r = s.get(u, timeout=25, **kw)
        t = r.content.decode(enc, 'replace') if enc else r.text
        print("##", tag, r.status_code, len(t)); print(t[:n].replace("\n", " ")); return t
    except Exception as e:
        print("##", tag, "ERR", repr(e)[:200])
t = show("THEME", "https://m.stock.naver.com/api/stocks/theme?page=1&pageSize=20", 1800)
try:
    g = json.loads(t); G = g.get("groups") or []
    print("keys", list(g), "n", len(G), g.get("totalCount"))
    no = G[0]["no"]
    t2 = show("THEME1", f"https://m.stock.naver.com/api/stocks/theme/{no}?page=1&pageSize=5", 3500)
except Exception as e: print("ERR", e)
h = show("PC theme", "https://finance.naver.com/sise/theme.naver?&page=1", 100, "euc-kr")
if h:
    i = h.find("sise_group_detail"); print(h[i-300:i+1500])
for ty in ("caution", "warning", "risk"):
    h = show("ALERT " + ty, f"https://finance.naver.com/sise/investment_alert.naver?type={ty}", 60, "euc-kr")
    if h: print(len(re.findall(r"code=(\w{6})", h)), re.findall(r"code=(\w{6})[^>]*>([^<]+)<", h)[:6])
h = show("MANAGE", "https://finance.naver.com/sise/management.naver", 60, "euc-kr")
if h: print(len(re.findall(r"code=(\w{6})", h)), re.findall(r"code=(\w{6})[^>]*>([^<]+)<", h)[:6])
L = json.loads(show("LIST", "https://m.stock.naver.com/api/stocks/marketValue/KOSDAQ?page=1&pageSize=2", 2500))
for k in ("up", "quant", "upper", "searchTop", "priceTop", "volumeUp"):
    show("RANK " + k, f"https://m.stock.naver.com/api/stocks/{k}/KOSDAQ?page=1&pageSize=2", 200)
for sym, n in (("KOSPI", 12000), ("KPI200", 12000), ("KOSDAQ", 12000), ("122630", 6000), ("233740", 6000), ("133690", 6000), ("091160", 6000), ("069500", 8000), ("409820", 3000), ("360750", 3000), ("005930", 12000)):
    try:
        d = market.fetch_daily(s, sym, n); print("KR", sym, len(d), d[0], d[-1])
    except Exception as e: print("KR", sym, "ERR", repr(e)[:150])
for sid in ("NASDAQ100", "NASDAQCOM", "DTB3", "DFF"):
    try:
        d = macro.fetch_series(s, sid, days=20000); print("FRED", sid, len(d), d[0], d[-1])
    except Exception as e: print("FRED", sid, "ERR", repr(e)[:150])
for rc, ix in ((".NDX", True), (".IXIC", True), (".INX", True), (".SOX", True), ("QQQ.O", False), ("QLD.K", False), ("QLD", False), ("TQQQ.O", False), ("SSO.K", False), ("SOXX.O", False), ("SOXL.K", False), ("SMH.O", False), ("SPY.K", False), ("SPY", False)):
    try:
        d = us.fetch_daily(rc, 15000, index=ix); print("US", rc, len(d), d[0][:5] if d else None, d[-1][:5] if d else None)
    except Exception as e: print("US", rc, "ERR", repr(e)[:120])
