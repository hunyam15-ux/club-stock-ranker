import gzip, json, time, sys, logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
from collector import market, universe, us
from collector.backtest_us import load
from collector.util import session
out = Path("probe_out"); out.mkdir(exist_ok=True)
UA = {"User-Agent": "club-stock-ranker hunyam15-ux", "Accept-Encoding": "gzip, deflate"}
def dump(n, o):
    with gzip.open(out / n, "wt", encoding="utf-8") as f: json.dump(o, f, ensure_ascii=False)
r = requests.get("https://www.sec.gov/files/company_tickers.json", headers=UA, timeout=40); print("P tickers", r.status_code, len(r.content))
tk = {x["ticker"]: x["cik_str"] for x in r.json().values()} if r.ok else {}
dump("tickers.json.gz", tk)
t = time.time()
for c in ("AAPL", "MU", "JPM", "TSM", "ASML", "BRK-B", "XOM", "LLY", "GOOGL", "NVO", "SHEL", "ANT", "GEV", "SNDK"):
    if c not in tk: print("P no cik", c); continue
    r = requests.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{tk[c]:010d}.json", headers=UA, timeout=60)
    print("P facts", c, r.status_code, len(r.content), "%.1fs" % (time.time() - t))
    if r.ok: dump(f"facts_{c}.json.gz", r.json())
    time.sleep(0.15)
got, spx = load("2016-04-30")
dump("us_px.json.gz", {"got": [[u, [[r[0], r[4]] for r in dd] if dd else None] for u, dd in got], "spx": [[r[0], r[4]] for r in spx]}); print("P us", len(got), "%.0fs" % (time.time() - t))
sess = session(); L = universe.fetch_listing(sess); ind = universe.fetch_industries(sess)
import yaml
uc = yaml.safe_load(open("config/settings.yaml"))["universe"]
C = [x for x in L if not universe.is_excluded(x, {**uc, "min_trade_value_mil": 0, "min_mcap_eok": uc["min_mcap_eok"] * 0.5})]
def one(it):
    try: return it, [[r[0], r[4]] for r in market.fetch_daily(session(), it["code"], 2900)]
    except Exception: return it, None
with ThreadPoolExecutor(8) as ex: K = list(ex.map(one, C))
dump("kr_px.json.gz", {"list": K, "industry": ind, "kospi": [[r[0], r[4]] for r in market.fetch_daily(sess, "KOSPI", 2900)], "listing": L}); print("P kr", len(K), "%.0fs" % (time.time() - t))
