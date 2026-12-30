import json, sys, logging, copy
from pathlib import Path
import yaml
sys.path.insert(0, ".")
logging.basicConfig(level=logging.WARNING); logging.getLogger("yfinance").setLevel(logging.CRITICAL)
from collector import backtest_us as B, us, sec_us
cfg = yaml.safe_load(open("config/scoring.yaml", encoding="utf-8"))
cfg["backtest"]["variants"] = [v for v in cfg["backtest"]["variants"] if v["id"] in ("vexempt",)]
data = B.load(cfg["backtest"]["start"])
for name, keys in (("지금(전년비+두분기 속도)", ("q_rev_g", "qoq_rev")), ("전년비+가속(계절 제거)", ("q_rev_g", "accel")), ("전년비만", ("q_rev_g",))):
    us.ACTUAL = keys
    b = B.run(cfg, Path("/tmp/u.json"), data)
    for k in ("now", "cycle", "ours", "weekly", "quarterly", "yearly"):
        v = b["variants"][k]; s, sp = v["stats"], v["split"]
        print("P %-22s %-10s CAGR %6.2f MDD %6.1f 샤프 %5s | 설계 %6s/%6s 검증 %6s/%6s | 회전 %5s %s" % (name, k, s["cagr"], s["mdd"], s["sharpe"], sp["설계 기간"].get("cagr"), sp["설계 기간"].get("mdd"), sp["검증 기간"].get("cagr"), sp["검증 기간"].get("mdd"), v["turnover_ann"], v.get("range") or ""))
