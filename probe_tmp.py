import json, sys, logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="L %(asctime)s %(message)s")
from collector import consensus, universe
from collector.groups import is_holdco
from collector.util import session
if sys.argv[1] == "hold":
    sess = session(); L = universe.fetch_listing(sess); ind = universe.fetch_industries(sess)
    FIN = {"은행", "증권", "손해보험", "생명보험", "창업투자", "카드", "기타금융"}
    C = [x for x in L if x["end_type"] == "stock" and (x["mcap_eok"] or 0) >= 1000 and not x["name"].endswith(("우", "우B"))]
    def one(x):
        try: _, summ = consensus.fetch_finance(session(), x["code"])
        except Exception as e: return x, None
        return x, {"name": x["name"], "summary": summ, "is_financial": ind.get(x["code"]) in FIN}
    with ThreadPoolExecutor(8) as ex: R = list(ex.map(one, C))
    H = {x["code"]: x["name"] for x, r in R if r and is_holdco(r)}
    print("P 지주사", len(H), "/", len(C), "실패", sum(1 for _, r in R if not r), list(H.values())[:90])
    Path("data/holdco.json").write_text(json.dumps(dict(sorted(H.items())), ensure_ascii=False, indent=0), encoding="utf-8")
else:
    b = json.load(open("site/data/backtest.json", encoding="utf-8"))
    print("P ==", b["benchmark"]["stats"]["cagr"], b["benchmark"]["stats"]["mdd"])
    for k, v in b["variants"].items():
        s, sp = v["stats"], v["split"]
        print("P %-11s %-22s CAGR %6.2f MDD %6.1f 샤프 %5s | 설계 %6s/%6s 검증 %6s/%6s | 회전 %5s 종목 %s %s" % (k, v["name"], s["cagr"], s["mdd"], s["sharpe"], sp["설계 기간"].get("cagr"), sp["설계 기간"].get("mdd"), sp["검증 기간"].get("cagr"), sp["검증 기간"].get("mdd"), v["turnover_ann"], v["avg_hold"], v.get("range") or ""))
    print("P 해마다", json.dumps(b["variants"]["now"]["holds"], ensure_ascii=False)); print("P 끝", b["variants"]["now"]["last"])
