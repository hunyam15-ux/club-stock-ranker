import json, sys, time, logging, statistics as st
from datetime import timedelta
from pathlib import Path
import yaml
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="P %(asctime)s %(message)s")
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
from collector import backtest_us as B, sec_us, us, yahoo_us
from collector.util import now_kst, session
cfg = yaml.safe_load(open("config/scoring.yaml", encoding="utf-8"))
t = time.time()
b = B.run(cfg, Path("/tmp/u.json"))
print("P 시간 %.0fs" % (time.time() - t), "cov", b["coverage_pct"], "S&P", b["benchmark"]["stats"]["cagr"], b["benchmark"]["stats"]["mdd"])
for k, v in b["variants"].items():
    s, sp = v["stats"], v["split"]
    print("P %-11s %-22s CAGR %6.2f MDD %6.1f 샤프 %5s | 설계 %6s/%6s 검증 %6s/%6s | 회전 %5s 종목 %s %s" % (k, v["name"], s["cagr"], s["mdd"], s["sharpe"], sp["설계 기간"].get("cagr"), sp["설계 기간"].get("mdd"), sp["검증 기간"].get("cagr"), sp["검증 기간"].get("mdd"), v["turnover_ann"], v["avg_hold"], v.get("range") or ""))
g = b["study"]; print("P 후보 평균", g["all"])
for x in g["groups"]: print("P %-24s n=%5d" % (x["name"], x["n"]), {h: "%+.2f t%.1f 이긴달%d%%" % (y["ex"], y["t"], y["win"]) for h, y in x["h"].items()})
print("P 연도별 보유", json.dumps(b["variants"]["cycle"]["holds"], ensure_ascii=False))
lst = us.pick_universe(us.fetch_listing(), 50); codes = [x["code"] for x in lst]
sec_us.refresh(codes, now_kst(), max_age=6)
fx = sec_us.FX(session()); day = now_kst().strftime("%Y-%m-%d"); D = {c: sec_us.load(c) for c in codes}
none = [c for c in codes if not (D[c] or {}).get("rows")]; print("P 지금 후보", len(codes), "SEC 없음", len(none), none)
cur = {}
for c in codes: cur.setdefault((D[c] or {}).get("cur"), []).append(c)
print("P 통화", {k: len(v) for k, v in cur.items()}, {k: v for k, v in cur.items() if k not in ("USD", None)})
old = [(c, D[c]["rows"][-1]["end"]) for c in codes if D[c] and D[c]["rows"] and D[c]["rows"][-1]["end"] < "2025-09-01"]; print("P 오래된 연간", old)
for k in ("revenue", "gross_profit", "op", "ni_parent", "ocf", "capex", "assets", "liabilities", "equity_parent", "current_assets", "current_liabilities", "inventories", "dps", "eps"):
    miss = [c for c in codes if D[c] and D[c]["rows"] and D[c]["rows"][-1].get(k) is None]; print("P 빈칸", k, len(miss), miss[:14])
noq = [c for c in codes if D[c] and not [q for q in D[c]["q"] if q[2] and q[0] > "2026-05"]]; print("P 최근 분기 매출 없음", len(noq), noq[:40])
for c in ("AAPL", "NVDA", "JPM", "TSM", "BRK.B", "XOM", "ASML", "SNDK", "ANT"):
    d = D.get(c)
    if d and d["rows"]: print("P", c, d["cur"], json.dumps(d["rows"][-1]), d["q"][-3:])
t = time.time(); e = yahoo_us.fetch_all(codes, now_kst()); print("P 야후 %d/%d %.0fs" % (len(e), len(codes), time.time() - t), {c: e.get(c) for c in ("MU", "TSM", "ANT", "LLY", "BRK.B")}, "없음", [c for c in codes if c not in e][:20])
