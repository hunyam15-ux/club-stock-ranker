import sys, logging
from pathlib import Path
import yaml
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="L %(message)s")
from collector import backtest_us as B
b = B.run(yaml.safe_load(open("config/scoring.yaml", encoding="utf-8")), Path("site/data/backtest_us.json"))
print("P", {k: (v["stats"]["cagr"], v["stats"]["mdd"]) for k, v in b["variants"].items()}, b["variants"]["hold"].get("beat"), b["variants"]["hold"].get("range"), b["variants"]["hold"].get("median"))
