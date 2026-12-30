import sys, json, numpy as np
sys.path.insert(0, '.')
from collector import backtest_lev as LV, market, macro, us
from collector.util import session
s = session()
# 1) 브라우저 직접 호출 가능 여부(CORS)
OR = {"Origin": "https://hunyam15-ux.github.io", "Referer": "https://hunyam15-ux.github.io/"}
for u in ("https://m.stock.naver.com/api/stocks/theme?page=1&pageSize=5", "https://m.stock.naver.com/api/stock/005930/basic",
          "https://api.stock.naver.com/stock/AAPL.O/basic", "https://polling.finance.naver.com/api/realtime/domestic/stock/005930,000660",
          "https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:005930,000660", "https://stock.naver.com/api/domestic/market/theme/list?page=1",
          "https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:005930&_callback=cb"):
    try:
        r = s.get(u, headers=OR, timeout=20); print("CORS", r.status_code, r.headers.get("access-control-allow-origin"), r.headers.get("content-type"), u[:95], r.text[:160].replace("\n", " "))
    except Exception as e: print("CORS ERR", u[:80], repr(e)[:100])
# 2) 지금 신호
for nm, d in (("KOSPI", [(r[0], r[4]) for r in market.fetch_daily(s, "KOSPI", 3000)]), ("KPI200", [(r[0], r[4]) for r in market.fetch_daily(s, "KPI200", 3000)]), ("NDX", [(r[0], r[4]) for r in us.fetch_daily(".NDX", 600, index=True)]), ("INX", [(r[0], r[4]) for r in us.fetch_daily(".INX", 600, index=True)])):
    p = np.array([v for _, v in d]); print("SIG", nm, d[-1], "MA200 %.1f  차이 %.1f%%  52주고점대비 %.1f%%" % (p[-200:].mean(), (p[-1]/p[-200:].mean()-1)*100, (p[-1]/p[-250:].max()-1)*100))
# 3) 섞었을 때 (2017-05~, 월별)
r = LV.run(None)
def ser(m, n): return dict(zip(m, n))
nd = {k: ser(r["variants"][k]["months"], r["variants"][k]["nav"]) for k in ("ndx1", "ndx1r", "ndx2", "ndx2r", "ndx3r")}
kd = [(x[0], x[4]) for x in market.fetch_daily(s, "KOSPI", 3000)]; kl = [(x[0], x[4]) for x in market.fetch_daily(s, "122630", 3000)]
dates = [d for d, _ in kd]; kp = np.array([v for _, v in kd]); lv = LV.align(dates, kl); on = LV.hold_mask(kp, dates, "M")
kr = np.concatenate([[0.0], lv[1:]/lv[:-1]-1]); sw = np.concatenate([[False], on[1:] != on[:-1]])
rule = np.cumprod((1+np.where(on, kr, 0.025/252))*np.where(sw, .999, 1.0))
K2r = ser(*LV.monthly(rule, dates)); K2 = ser(*LV.monthly(lv/lv[0], dates)); K1 = ser(*LV.monthly(kp/kp[0], dates))
bk = json.load(open("site/data/backtest.json")); bu = json.load(open("site/data/backtest_us.json"))
def pure(v, rf=0.025):   # 채권·현금 20%를 뺀 종목만의 수익
    m, n = v["months"], v["nav"]; prev = 1.0; out = {}
    for a, b in zip(m, n): out[a] = ((b/prev-1) - .2*((1+rf)**(1/12)-1))/.8; prev = b
    return out
pk, pu = pure(bk["variants"]["cycle"]), pure(bu["variants"]["cycle"])
ms = [m for m in bk["variants"]["cycle"]["months"] if m in pu and m in nd["ndx2r"] and m in K2r and m <= "2026-12"]
def mr(sr):
    keys = sorted(sr); prev = {b: a for a, b in zip(keys, keys[1:])}
    return {m: sr[m]/sr[prev[m]]-1 for m in keys if m in prev}
R = {"나스닥2배+규칙": mr(nd["ndx2r"]), "나스닥1배": mr(nd["ndx1"]), "나스닥2배": mr(nd["ndx2"]), "나스닥3배+규칙": mr(nd["ndx3r"]), "코스피2배+규칙": mr(K2r), "코스피2배": mr(K2), "코스피": mr(K1), "국내종목": pk, "해외종목": pu}
def mix(w):
    v, pkv, dd, x, yr = 1.0, 1.0, 0.0, [], {}
    for m in ms:
        g = sum(a*R[k][m] for k, a in w.items()) + (1-sum(w.values()))*((1.025)**(1/12)-1)
        v *= 1+g; pkv = max(pkv, v); dd = min(dd, v/pkv-1); x.append(g); yr[m[:4]] = yr.get(m[:4], 1)*(1+g)
    n = len(ms)/12; return "연 %.1f%% 최대손실(월) %.0f%% 최악의해 %.0f%%" % ((v**(1/n)-1)*100, dd*100, (min(yr.values())-1)*100), {k: round((q-1)*100) for k, q in yr.items()}
print("기간", ms[0], ms[-1], len(ms))
for nm, w in {"기본형(국내+해외 80%)": {"국내종목": .4, "해외종목": .4}, "나스닥2배+규칙 100": {"나스닥2배+규칙": 1}, "코스피2배+규칙 100": {"코스피2배+규칙": 1}, "나스닥1배 100": {"나스닥1배": 1}, "코스피 100": {"코스피": 1},
              "40/30/30(종목)": {"나스닥2배+규칙": .4, "코스피2배+규칙": .3, "국내종목": .15, "해외종목": .15}, "50/50 2배": {"나스닥2배+규칙": .5, "코스피2배+규칙": .5}, "70/30(종목)": {"나스닥2배+규칙": .7, "국내종목": .15, "해외종목": .15},
              "국내종목 100": {"국내종목": 1}, "해외종목 100": {"해외종목": 1}}.items():
    print("MIX", nm, *mix(w))
