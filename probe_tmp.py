import json, sys, logging
from pathlib import Path
import yaml
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="L %(asctime)s %(message)s"); logging.getLogger("yfinance").setLevel(logging.CRITICAL)
from collector import us
cfg = yaml.safe_load(open("config/scoring.yaml", encoding="utf-8"))
u = us.collect(cfg); R = u["recs"]
up = us.select(R, 20, cfg, {"BAM", "MPWR"}, set())
f = lambda v, n=2: "-" if v is None else round(v, n)
for r in sorted(R, key=lambda r: -r["pick"]["score"])[:26]:
    p = r["pick"]; print("P %-6s %-22s %5.1f 퀄%3d 가%3d 성%3d 추%3d 안%3d %s | q %s qoq %s fwd %s eps %s rev90 %s exp %s | F %s 대가 %s PER %s PBR %s fcfy %s 부채 %s %s | %s %s" % (r["code"], r["name"][:20], p["score"], p["quality"], p["value"], p["growth"], p["trend"], p["low_vol"], "꺾임" if r["trend_break"] else "", f(r["q_rev_g"]), f(r["qoq_rev"]), f(r["fwd_rev_g"]), f(r["fwd_eps_g"]), f(r["rev90"]), f(r["expect"]),
        (r["fscore"] or {}).get("score"), f((r["masters"] or {}).get("ratio")), f(r["per"], 1), f(r["pbr"], 1), f(r["fcfy"], 3), f(r["debt_ratio"], 0), r["fin_src"], r["weight_pct"], r["bucket"]))
print("P 가치주", up["value"])
for r in sorted((r for r in R if r["pick"]["quality"] >= 50 and not r["loss"]), key=lambda r: -r["pick"]["value"])[:14]: print("P  val %-6s %-20s 가%3d 퀄%3d 점%5.1f PER %s PBR %s fcfy %s 여력 %s %s %s" % (r["code"], r["name"][:18], r["pick"]["value"], r["pick"]["quality"], r["pick"]["score"], f(r["per"], 1), f(r["pbr"], 2), f(r["fcfy"], 3), f(r["mos_pct"], 0), "꺾임" if r["trend_break"] else "", r["industry"]))
for c in ("ANT", "TSM", "NVDA", "GOOGL", "MU", "AAPL"):
    r = next(r for r in R if r["code"] == c); print("P *", c, r["pick"], {k: f(r.get(k), 3) for k in ("q_rev_g", "qoq_rev", "fwd_rev_g", "fwd_eps_g", "rev90", "expect", "per", "pbr", "mom", "ret_3m", "vol_annual")}, r["fin_src"], r["fin_cur"], r["fscore"] and (r["fscore"]["score"], r["fscore"]["known"]), len(r["_fin"]))
miss = {k: sum(1 for r in R if r.get(k) is None) for k in ("per", "pbr", "ep", "bp", "fcfy", "fscore", "masters", "debt_ratio", "q_rev_g", "qoq_rev", "fwd_rev_g", "fwd_eps_g", "rev90", "expect", "roa", "margin", "fwd_per")}; print("P 빈칸/", len(R), miss)
odd = [(r["code"], f(r["per"], 1), f(r["ep"] and 1 / r["ep"], 1), f(r["pbr"], 2), f(r["bp"] and 1 / r["bp"], 2)) for r in R if r["per"] and r["ep"] and r["ep"] > 0 and not 0.6 < r["per"] * r["ep"] < 1.7]; print("P PER 어긋남", len(odd), odd[:40])
