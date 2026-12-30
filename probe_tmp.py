import json, sys, time, logging
from pathlib import Path
import yaml
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="L %(asctime)s %(message)s")
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
from collector import backtest_us as B, gurus, sec_us, us, yahoo_us
from collector.util import now_kst, session
def show(b):
    print("P ==", b["benchmark"]["name"], b["benchmark"]["stats"]["cagr"], b["benchmark"]["stats"]["mdd"], "cov", b.get("coverage_pct"))
    for k, v in b["variants"].items():
        s, sp = v["stats"], v["split"]
        print("P %-11s %-22s CAGR %6.2f MDD %6.1f 샤프 %5s | 설계 %6s/%6s 검증 %6s/%6s | 회전 %5s 종목 %s %s" % (k, v["name"], s["cagr"], s["mdd"], s["sharpe"], sp["설계 기간"].get("cagr"), sp["설계 기간"].get("mdd"), sp["검증 기간"].get("cagr"), sp["검증 기간"].get("mdd"), v["turnover_ann"], v["avg_hold"], v.get("range") or ""))
    for x in b["study"]["groups"]: print("P %-24s n=%5d" % (x["name"], x["n"]), {h: "%+.2f t%.1f 이긴달%d%%" % (y["ex"], y["t"], y["win"]) for h, y in x["h"].items()})
if sys.argv[1] == "us":
    try: gurus.fetch(session(), Path("/tmp/g.json")); g = json.load(open("/tmp/g.json")); print("P gurus", [(x["name"], x.get("period"), x.get("error") or x.get("n")) for x in g["gurus"]])
    except Exception as e: print("P gurus ERR", repr(e)[:300])
    cfg = yaml.safe_load(open("config/scoring.yaml", encoding="utf-8"))
    codes = [x["code"] for x in us.pick_universe(us.fetch_listing(), 50)]
    t = time.time(); r = sec_us.refresh(codes, now_kst(), max_age=6); print("P SEC", r["ok"], r["none"], r["err"][:5], "%.0fs" % (time.time() - t))
    t = time.time(); print("P 야후 재무로 채움", sec_us.fill_yahoo(codes, now_kst()), "%.0fs" % (time.time() - t))
    e = yahoo_us.fetch_all(codes, now_kst()); print("P 추정치", len(e), len(codes), e.get("BRK B"))
    day = now_kst().strftime("%Y-%m-%d"); src = {}
    for c in codes: d, s = sec_us.live(c, day); src.setdefault(s, []).append(c)
    print("P 출처", {k: len(v) for k, v in src.items()}, src.get("야후"), src.get(None))
    for c in ("TSM", "XOM", "BRK B", "ANT", "TM", "VZ"):
        d, s = sec_us.live(c, day); print("P", c, s, (d or {}).get("cur"), [(r["year"], r["revenue"], r["ni_parent"], r["ocf"], r["capex"]) for r in ((d or {}).get("rows") or [])[-3:]])
    show(B.run(cfg, Path("site/data/backtest_us.json")))
else:
    show(json.load(open("site/data/backtest.json", encoding="utf-8")))
