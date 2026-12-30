import json
b = json.load(open("/tmp/b.json"))
print("P mode", b["mode"], "cov", b["coverage_pct"], "코스피", b["benchmark"]["stats"]["cagr"], b["benchmark"]["stats"]["mdd"])
for k, v in b["variants"].items():
    s, sp = v["stats"], v["split"]
    print("P %-11s %-22s CAGR %6.2f MDD %6.1f 샤프 %5s | 설계 %6s/%6s 검증 %6s/%6s | 회전 %5s 종목 %s %s" % (k, v["name"], s["cagr"], s["mdd"], s["sharpe"], sp["설계 기간"].get("cagr"), sp["설계 기간"].get("mdd"), sp["검증 기간"].get("cagr"), sp["검증 기간"].get("mdd"), v["turnover_ann"], v["avg_hold"], v.get("range") or ""))
st = b["study"]; print("P 후보 평균", st["all"])
for g in st["groups"]: print("P %-24s n=%5d" % (g["name"], g["n"]), {h: "%+.2f t%.1f 이긴달%d%%" % (x["ex"], x["t"], x["win"]) for h, x in g["h"].items()})
