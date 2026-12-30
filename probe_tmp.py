import sys, re, json
sys.path.insert(0, ".")
from collector import sec_us as S
def show(c, pat, forms=S.ANNUAL):
    js = S._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{S.cik_of(c):010d}.json"); F = js.get("facts") or {}
    print("P ==", c, js.get("entityName"), {t: (len(v), max((x["end"] for g in v.values() for L in g["units"].values() for x in L), default="")) for t, v in F.items()})
    rows = []
    for t, v in F.items():
        for tag, g in v.items():
            if not re.search(pat, tag): continue
            for u, L in g["units"].items():
                A = [x for x in L if x.get("start") and 340 <= S._days(x) <= 385]; Q = [x for x in L if x.get("start") and 80 <= S._days(x) <= 100]
                if A or Q: rows.append((max((x["end"] for x in A), default="-"), max((x["end"] for x in Q), default="-"), tag, u, len(A), len(Q), (A or Q)[-1]["val"], (A or Q)[-1]["form"]))
    for r in sorted(rows, key=lambda r: (r[0], r[1], r[4]), reverse=True)[:9]: print("P    ", r)
REV, CAP = r"^(Revenue|Revenues|Sales|Operating.*Revenue|.*Revenue(s)?(Net|From).*|TotalRevenue.*|InterestAndDividendIncomeOperating|NoninterestIncome)", r"(Payments.*(Property|Productive|Capital|Construct|Plant|Oil|Utilit)|Purchase.*Property|Capital.*Expend)"
for c in ("LHX", "TFC", "C", "NEE", "PLD", "SO", "DUK", "XOM", "VMRK"): show(c, REV)
for c in ("VZ", "COP", "NEE", "SAP", "TM", "BABA", "TTE", "SHEL"): show(c, CAP)
for c in ("TSM", "TM", "PBR", "NU", "BHP", "IBN", "CNI", "XOM"): show(c, r"^(ProfitLoss|ProfitLossAttributableToOwnersOfParent|NetIncomeLoss)$")
for c in ("SPCX", "HONA", "ANT", "BRK B"): print("P cik", c, S.cik_of(c))
