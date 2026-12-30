import json, time, sys
import requests
UA = "club-stock-ranker research (https://github.com/hunyam15-ux/club-stock-ranker; hunyam15-ux@users.noreply.github.com)"
def g(u, h=None):
    try:
        t = time.time(); r = requests.get(u, headers=h or {"User-Agent": UA, "Accept-Encoding": "gzip, deflate"}, timeout=40)
        print("SEC", r.status_code, len(r.content), "%.1fs" % (time.time() - t), u[:90], r.text[:110].replace("\n", " ") if r.status_code != 200 else "")
        return r
    except Exception as e: print("SEC ERR", u[:80], repr(e)[:120])
g("https://www.sec.gov/files/company_tickers.json")
g("https://data.sec.gov/submissions/CIK0000320193.json")
r = g("https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json")
g("https://data.sec.gov/api/xbrl/frames/us-gaap/NetIncomeLoss/USD/CY2023Q1.json")
g("https://data.sec.gov/submissions/CIK0000320193.json", {"User-Agent": "Sample Research sample@example.org"})
g("https://data.sec.gov/submissions/CIK0000320193.json", {"User-Agent": "Mozilla/5.0"})
import yfinance as yf
print("yfinance", yf.__version__)
t0 = time.time()
for c in ("MU", "AAPL", "LLY", "TSM", "JPM", "ANT"):
    try:
        k = yf.Ticker(c); i = k.info
        print("YF", c, "%.1fs" % (time.time() - t0), {x: i.get(x) for x in ("shortName", "currency", "financialCurrency", "trailingPE", "forwardPE", "priceToBook", "returnOnEquity", "debtToEquity", "currentRatio", "freeCashflow", "operatingCashflow", "earningsGrowth", "revenueGrowth", "targetMeanPrice", "numberOfAnalystOpinions", "marketCap", "enterpriseToEbitda")})
        for n in ("earnings_estimate", "revenue_estimate"):
            d = getattr(k, n); print("  ", n, None if d is None or d.empty else d.round(3).to_dict("index"))
        cf, bs, inc = k.cashflow, k.balance_sheet, k.income_stmt
        print("   cf", cf.shape, [str(x)[:10] for x in cf.columns], [x for x in cf.index if "Free" in x or "Operating Cash" in x][:4]); print("   bs", bs.shape, [x for x in bs.index if x in ("Total Debt", "Stockholders Equity", "Current Assets", "Current Liabilities", "Total Assets", "Ordinary Shares Number")]); print("   is", inc.shape, [x for x in inc.index][:40])
    except Exception as e: print("YF ERR", c, repr(e)[:200])
print("총", "%.1fs" % (time.time() - t0))
