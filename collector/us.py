"""해외(미국 상장) 주식: 네이버 증권 worldstock API 로 수집 → 국내와 같은 선정 틀(strategy.portfolio_weights)에 넣는다.

- 후보군: 나스닥·뉴욕거래소에서 시총이 기준(달러) 이상인 회사. TSMC·ASML 같은 ADR 포함, 한국 기업 ADR·우선주·중복 클래스 제외.
  점수는 큰 회사(big_mcap_busd 이상)끼리 줄을 세운 순위이고, 그보다 작은 회사(small)는 그 줄에 끼워 넣었을 때의 자리다.
- 네이버: 시세·시총, PER·PBR·EPS·BPS, 연간 3년·분기 5개 실적, 애널리스트 평균 목표가, 1년 일봉.
- SEC 공시(sec_us.py): 10여 년치 매출·이익·현금흐름·부채 → F-스코어, 대가 점검표, 잉여현금 수익률, 부채비율. 비었거나 묵은 회사는 야후 재무제표.
- 야후 파이낸스(yahoo_us.py): 다음 회계연도 매출·이익 추정치와 추정치가 3개월 새 오르내린 정도.
  퀄리티 = 대가 기준·F-스코어·ROE·ROA·영업이익률, 성장 = 최근 분기 실적 절반 + 앞으로의 전망 절반. 적자·신규 상장도 후보.
- 못 받은 값은 None. 가격·목표가는 달러 그대로 둔다.
"""
from __future__ import annotations

import copy
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import aipicks, sec_us, strategy, thesis, yahoo_us
from .util import get, log, now_kst, now_local, session, to_num

A = "https://api.stock.naver.com"
KOREAN = re.compile(r"하이닉스|신한금융|KB금융|우리금융|SK텔레콤|한국전력|포스코|LG디스플레이|^KT\b|케이티")
FIN = re.compile(r"은행|보험|금융|투자 관리|핀테크|대출")
# 네이버 해외 업종은 100여 개로 잘게 나뉘어 있어(정유·탐사·통합오일이 따로) 쏠림을 못 막는다 → 큰 업종으로 묶는다. 위에서부터 먼저 맞는 것.
BROAD = [(k, re.compile(v)) for k, v in (
    ("반도체·하드웨어", r"반도체|하드웨어|전자 장비|소형 장치|통신 및 네트워킹|사무용|가정용 전자"),
    ("에너지", r"오일|가스 탐사|석유|석탄|우라늄|재생|에너지"),
    ("유틸리티", r"유틸리티|전력"),
    ("금융", r"은행|보험|금융|투자|펀드|핀테크|중개|증권|대출"),
    ("헬스케어", r"제약|의료|의학|생명|건강|헬스|병원|바이오"),
    ("부동산", r"REIT|부동산|리츠"),
    ("소프트웨어·인터넷", r"소프트웨어|IT 서비스|온라인|인터넷|블록체인|클라우드"),
    ("통신·미디어", r"통신|방송|미디어|엔터테인먼트|출판|광고"),
    ("필수소비재", r"음료|식품|담배|양조|증류주|필수|생활|농"),
    ("경기소비재", r"소매|할인점|자동차|타이어|의류|제화|여가|레스토랑|호텔|레저|여행|주택|가구|백화점|게임|장난감|신발|카지노|유통|교육"),
    ("산업재", r"항공우주|방위|기계|건설|운송|물류|철도|항공|해운|전기 부품|산업|환경|경영 지원|비즈니스|인력|상업|중장비|트럭|중전기|고용|정보 서비스"),
    ("소재", r"금$|금속|채굴|철|화학|광|종이|포장|구리|알루미늄|비금속|건축 자재|목재"),
)]


def broad_sector(ind: str | None) -> str:
    for k, pat in BROAD:
        if pat.search(ind or ""):
            return k
    return ind or "기타"


_local = threading.local()


def _s():
    if not hasattr(_local, "s"):
        _local.s = session()
        _local.s.headers.update({"Referer": "https://m.stock.naver.com/"})
    return _local.s


def _js(path: str, **kw):
    return get(_s(), A + path, timeout=20, **kw).json()


def company_key(eng: str) -> str:
    """알파벳 A/C 처럼 같은 회사의 여러 클래스를 하나로."""
    e = re.sub(r"\b(ADR|ADS|Class [A-Z]|Cl [A-Z]|Series [A-Z]|Pref.*)\b", "", eng or "", flags=re.I)
    return re.sub(r"[^a-z0-9]", "", e.lower())


def fetch_listing(pages: int = 12, min_busd: float = 0) -> list[dict]:
    """거래소마다 시총이 큰 순서로 100종목씩 pages 쪽. min_busd 를 주면 그보다 작은 회사가 나오는 쪽에서 멈춘다"""
    out = []
    for ex in ("NASDAQ", "NYSE"):
        for p in range(1, pages + 1):
            got = _js(f"/stock/exchange/{ex}/marketValue", params={"page": p, "pageSize": 100}).get("stocks") or []
            for x in got:
                out.append({"rcode": x.get("reutersCode"), "code": x.get("symbolCode"), "name": x.get("stockName") or x.get("stockNameEng"),
                            "eng": x.get("stockNameEng") or "", "type": x.get("stockEndType"), "exchange": ex,
                            "price": to_num(x.get("closePrice")), "change_pct": to_num(x.get("fluctuationsRatio")),
                            "mcap_usd": to_num(x.get("marketValueRaw")), "status": x.get("marketStatus"),
                            "price_time": x.get("localTradedAt"),
                            "trade_usd": (to_num(x.get("accumulatedTradingVolume")) or 0) * (to_num(x.get("closePrice")) or 0),
                            "sector": (x.get("industryCodeType") or {}).get("industryGroupKor")})
            if not got or (to_num(got[-1].get("marketValueRaw")) or 0) < min_busd * 1e9:
                break
    return out


def pick_universe(listing: list[dict], min_busd: float) -> list[dict]:
    seen, out = set(), []
    for x in sorted(listing, key=lambda x: -(x["mcap_usd"] or 0)):
        if x["type"] != "stock" or not x["price"] or (x["mcap_usd"] or 0) < min_busd * 1e9:
            continue
        if KOREAN.search(x["name"]) or "우선주" in x["name"] or re.search(r"\bPref", x["eng"]):
            continue
        k = company_key(x["eng"])
        if k in seen:
            continue
        seen.add(k)
        out.append({**x, "group": k})
    return out


def parse_finance(js: dict) -> dict[str, list]:
    """{항목: [오래된→최근 값]}"""
    keys = sorted(t["key"] for t in js.get("trTitleList") or [] if t.get("isConsensus") != "Y")
    out = {"_keys": keys}
    for r in js.get("rowList") or []:
        out[r["title"]] = [to_num((r["columns"].get(k) or {}).get("value")) for k in keys]
    return out


def fetch_daily(rcode: str, days: int = 420, index: bool = False) -> list[list]:
    end = now_local() + timedelta(days=1)
    js = _js(f"/chart/foreign/{'index' if index else 'item'}/{rcode}/day",
             params={"startDateTime": f"{end - timedelta(days=days):%Y%m%d}0000", "endDateTime": f"{end:%Y%m%d}0000"})
    out = []
    for r in js if isinstance(js, list) else []:
        d, c = str(r["localDate"]), r.get("closePrice")
        if c:
            out.append([f"{d[:4]}-{d[4:6]}-{d[6:]}", r.get("openPrice"), r.get("highPrice"), r.get("lowPrice"), c,
                        r.get("accumulatedTradingVolume")])
    return out


def fetch_one(u: dict) -> dict:
    r = dict(u)
    rc = u["rcode"]
    try:
        info = {i["code"].lower(): to_num(re.sub(r"[배%]|USD", "", str(i.get("value") or "")))
                for i in _js(f"/stock/{rc}/basic").get("stockItemTotalInfos") or []
                if i["code"] in ("per", "pbr", "eps", "bps", "dividendYieldRatio", "highPriceOf52Weeks", "lowPriceOf52Weeks")}
        integ = _js(f"/stock/{rc}/integration")
        cons = integ.get("consensusInfo") or {}
        r.update(per=info.get("per"), pbr=info.get("pbr"), eps=info.get("eps"), bps=info.get("bps"),
                 div_yield=info.get("dividendyieldratio"), consensus=to_num(cons.get("priceTargetMean")),
                 cons_low=to_num(cons.get("priceTargetLow")), cons_high=to_num(cons.get("priceTargetHigh")),
                 cons_date=cons.get("createDate"),
                 summary=re.split(r"(?<=다\.)\s*", str(integ.get("corporateOverview") or "").strip())[0][:160])
        r["fin"] = parse_finance(_js(f"/stock/{rc}/finance/annual"))
        r["q"] = parse_finance(_js(f"/stock/{rc}/finance/quarter"))
        r["_daily"] = fetch_daily(rc)
        r["ok"] = True
    except Exception as e:  # noqa: BLE001
        r["ok"] = False
        r["err"] = str(e)[:100]
    return r


# ------------------------------------------------------------------ 지표
def _growth(a, b):
    return b / a - 1 if a and b is not None and a > 0 else None


def derive(r: dict, haircut: float) -> dict:
    f, q = r.get("fin") or {}, r.get("q") or {}
    rev, ebit, ni, roa = (f.get(k) or [] for k in ("매출액", "EBIT", "당기순이익", "ROA"))
    cl = [x[4] for x in r.get("_daily") or []]
    r["industry"] = r.get("sector") or "기타"
    r["is_financial"] = bool(FIN.search(r["industry"]))
    r["sector"] = broad_sector(r["industry"])
    r["roe"] = r["eps"] / r["bps"] * 100 if r.get("eps") is not None and (r.get("bps") or 0) > 0 else None
    r["roa"] = roa[-1] if roa else None
    r["margin"] = ebit[-1] / rev[-1] * 100 if rev and ebit and rev[-1] and ebit[-1] is not None and not r["is_financial"] else None
    r["rev_g"] = _growth(rev[-2], rev[-1]) if len(rev) >= 2 else None
    r["ni_g"] = _growth(ni[-2], ni[-1]) if len(ni) >= 2 else None
    qk = "당기순이익" if r["is_financial"] else "EBIT"
    qs = q.get(qk) or []
    r["q_g"] = _growth(qs[0], qs[-1]) if len(qs) >= 5 else None   # 최근 분기 vs 1년 전 같은 분기
    qr = q.get("매출액") or []
    r["q_rev_g"] = _growth(qr[0], qr[-1]) if len(qr) >= 5 else None
    r["qoq_rev"] = None
    if len(qr) >= 2:
        k = min(2, len(qr) - 1)                      # 최근 두 분기 평균(자료가 두 분기뿐이면 한 번)
        g = _growth(qr[-1 - k], qr[-1])
        r["qoq_rev"] = (1 + g) ** (1 / k) - 1 if g is not None else None
    r["expect"] = r["consensus"] / r["price"] - 1 if r.get("consensus") else None
    r["mom"] = cl[-21] / cl[-min(len(cl), 252)] - 1 if len(cl) >= 150 else None
    w = cl[-252:]
    r["ret_12m"] = (cl[-1] / w[0] - 1) * 100 if len(cl) >= 200 else None
    r["ret_3m"] = (cl[-1] / cl[-63] - 1) * 100 if len(cl) >= 63 else None
    r["ma200"] = sum(cl[-200:]) / 200 if len(cl) >= 200 else None
    r["gap200"] = (cl[-1] / r["ma200"] - 1) * 100 if r["ma200"] else None
    r["trend_break"] = bool(r["ma200"] and cl[-1] < r["ma200"])
    r["low_60"] = min(cl[-60:]) if len(cl) >= 60 else None
    if len(w) >= 60:
        rt = [b / a - 1 for a, b in zip(w, w[1:])]
        mu = sum(rt) / len(rt)
        r["vol_annual"] = (sum((x - mu) ** 2 for x in rt) / (len(rt) - 1)) ** 0.5 * 252 ** 0.5 * 100
    else:
        r["vol_annual"] = None
    r["target"] = r["consensus"] * (1 - haircut) if r.get("consensus") else None
    up = (r["target"] / r["price"] - 1) * 100 if r["target"] else None
    r["mos_pct"] = up
    r["score"] = {"grade": "white", "total": 0, "upside_pct": up, "quality_fails": []}
    r["pre_gate"] = None    # 적자·신규 상장도 후보(2026-12-29~). 자료 없는 항목은 pick_scores 에서 30점
    r["loss"] = bool(ni and ni[-1] is not None and ni[-1] <= 0)
    r["new_listing"] = len(cl) < 150
    return r


def plan(r: dict, split: list[float]) -> dict:
    p = r["price"]
    e = [p, min(p * 0.95, max(r.get("low_60") or 0, p * 0.92)), p * 0.90]
    avg = sum(a * b for a, b in zip(e, split))
    stop, t = avg * 0.92, r["target"] if (r["target"] or 0) > p else None      # 목표가보다 비싼 종목은 익절 가격을 내지 않는다
    rd = lambda x: round(x, 2)  # noqa: E731
    return {"entries": [{"price": rd(x), "ratio": s} for x, s in zip(e, split)], "entry1": rd(e[0]), "stop": rd(min(stop, e[2] * 0.98)),
            "tp1": rd(p + (t - p) / 2) if t else None, "tp2": rd(t) if t else None}


def notes(r: dict) -> dict:
    pc = lambda x: f"{x * 100:+.0f}%"  # noqa: E731
    ideas, risks = [], []
    up = r["score"]["upside_pct"]
    if up is not None and up >= 10:
        ideas.append(f"애널리스트 평균 목표가 ${r['consensus']:,.0f} — 10% 깎아도 {up:+.0f}% 여력")
    if (r.get("q_g") or 0) > 0.1:
        ideas.append(f"최근 분기 {'순이익' if r['is_financial'] else '영업이익'} 1년 전보다 {pc(r['q_g'])}")
    if (r.get("q_rev_g") or 0) > 0.15:
        ideas.append(f"최근 분기 매출 1년 전보다 {pc(r['q_rev_g'])}")
    elif (r.get("ni_g") or 0) > 0.1:
        ideas.append(f"지난 회계연도 순이익 {pc(r['ni_g'])}")
    if (r.get("fwd_rev_g") or 0) >= 0.12 and r.get("n_est"):
        ideas.append(f"내년 매출 {pc(r['fwd_rev_g'])} 예상(애널리스트 {r['n_est']}명)")
    if (r.get("rev90") or 0) >= 0.05:
        ideas.append(f"내년 이익 추정치가 3개월 새 {pc(r['rev90'])} 올라감")
    fs = r.get("fscore") or {}
    if fs.get("known", 0) >= 6 and fs["score"] / fs["known"] >= 0.75:
        ideas.append(f"F-스코어 {fs['score']}/{fs['known']} — 재무가 좋아지는 중")
    if (r.get("fcfy") or 0) >= 0.05:
        ideas.append(f"잉여현금 수익률 {r['fcfy'] * 100:.0f}%(3년 평균)")
    if (r.get("roe") or 0) >= 15:
        ideas.append(f"ROE {r['roe']:.0f}%" + (f", 영업이익률 {r['margin']:.0f}%" if r.get("margin") else ""))
    if r.get("per") and r["per"] < 18:
        ideas.append(f"PER {r['per']:.1f}배")
    if r.get("ret_3m") is not None and r["ret_3m"] < -15:
        risks.append(f"3개월 새 {r['ret_3m']:.0f}% 하락")
    if r.get("ma200") and r["price"] < r["ma200"]:
        risks.append("200일 평균 아래 — 하락 추세")
    if (r.get("per") or 0) > 35:
        risks.append(f"PER {r['per']:.0f}배로 높은 편")
    if (r.get("q_g") or 0) < -0.05:
        risks.append(f"최근 분기 이익 1년 전보다 {pc(r['q_g'])}")
    if (r.get("rev90") or 0) <= -0.05:
        risks.append(f"내년 이익 추정치가 3개월 새 {pc(r['rev90'])} 내려감")
    if (r.get("fwd_rev_g") or 0) < 0:
        risks.append(f"내년 매출 {pc(r['fwd_rev_g'])} 예상")
    if (r.get("debt_ratio") or 0) > 250:
        risks.append(f"부채비율 {r['debt_ratio']:.0f}%")
    if r.get("fcfy") is not None and r["fcfy"] < 0:
        risks.append("최근 3년 잉여현금흐름이 마이너스")
    if fs.get("known", 0) >= 6 and fs["score"] / fs["known"] <= 0.35:
        risks.append(f"F-스코어 {fs['score']}/{fs['known']} — 재무 악화 신호")
    if (r.get("vol_annual") or 0) > 50:
        risks.append(f"변동성 큼(연 {r['vol_annual']:.0f}%)")
    if r.get("cons_low") and r["cons_low"] < r["price"] * 0.85:
        risks.append(f"목표가 의견 갈림(최저 ${r['cons_low']:,.0f})")
    if r.get("loss"):
        risks.append("지난 회계연도 적자")
    if r.get("new_listing"):
        risks.append("상장한 지 얼마 안 돼 추세·변동성 자료가 부족")
    if up is not None and up < 0:
        risks.append(f"주가가 10% 깎은 목표가보다 이미 {(1 / (1 + up / 100) - 1) * 100:.0f}% 높음")
    risks.append("달러 자산 — 원화가 오르면 환손실")
    return {"ideas": ideas, "risks": risks}


def config_for(cfg: dict) -> dict:
    o = cfg["overseas"]
    c = copy.deepcopy(cfg)
    s = c["strategy"]
    s["quality_gate"] = {"enabled": False}
    s["diversification"]["max_per_sector"] = o.get("max_per_sector", 99)
    s["selection"]["mode"] = "pool"
    if s["selection"].get("minus"):
        s["selection"]["minus"].update(o.get("minus") or {})
    s["core_satellite"].update(satellite_size=0, core_min_mcap_eok=0)
    return c


def select(recs: list[dict], cash_pct: float, cfg: dict, prev: set, prev_value: set | None = None, ai: dict | None = None) -> dict:
    """점수·등급·비중. recs 에 pick·weight_pct 가 달린다."""
    c = config_for(cfg)
    aipicks.attach(ai, recs)
    strategy.unify(recs, c["strategy"]["selection"])
    port = strategy.portfolio_weights(recs, cash_pct, c, prev=prev, prev_value=prev_value, ai=ai)
    for e in port["log"]:
        if e.get("why") and not e.get("ai"):
            e["why"] = e["why"].replace("후보 중", "해외 후보 중").replace("점수가 더 높은", "해외에서 점수가 더 높은")
    port["rules"]["min_mcap_busd"] = cfg["overseas"]["min_mcap_busd"]
    for r in recs:
        r["plan"] = plan(r, cfg["strategy"]["entry_split"])
        r["thesis"] = notes(r)
        r["process"] = thesis.process(r, c["strategy"]["selection"])
        if r.get("weight_why"):
            r["weight_why"] = r["weight_why"].replace("안전마진", "목표가까지")
    return port


ACTUAL = ("q_rev_g", "qoq_rev")                          # 최근 분기 매출(전년비) · 최근 두 분기 매출 증가 속도
FORWARD = ("fwd_rev_g", "fwd_eps_g", "rev90", "expect")   # 내년 매출·이익 추정 증가율 · 3개월간 추정치 상향폭 · 목표가까지 기대 상승률


def add_growth_and_quality(recs: list[dict], forward=FORWARD, actual=ACTUAL) -> None:
    """성장 = 이미 나온 분기 실적(절반) + 애널리스트가 보는 앞날(절반).
    지난 회계연도 이익 증가율은 경기 반등(기저효과)에 휘둘려 쓰지 않는다. 과거 추정치 기록이 없는 백테스트에서는 forward=() 로 실적만 쓴다.
    없는 자료는 30점(다른 항목과 같은 원칙). 절반 넘는 종목에서 비어 있는 항목은 그날 자료를 못 받은 것으로 보고 모두에게서 뺀다."""
    main = [r for r in recs if not r.get("small")] or recs       # 작은 회사는 큰 회사 줄에 끼워 넣었을 때의 순위로 잰다
    p = {k: strategy._pct({r["code"]: r.get(k) for r in main}) for k in (*actual, *forward, "roa", "margin")}
    fwd = [k for k in forward if len(p[k]) >= len(main) / 2]
    if len(main) < len(recs):
        for k, q in p.items():
            q.update(strategy._pct({r["code"]: r.get(k) for r in recs if r.get("small")}, ref={r["code"]: r.get(k) for r in main}))
    for r in recs:
        c = r["code"]
        parts = [sum(p[k].get(c, 30.0) for k in ks) / len(ks) for ks in (actual, fwd) if ks]
        r["growth"] = sum(parts) / len(parts)
        r["quality_extra"] = [p[k].get(c) for k in ("roa", "margin")]


def enrich(recs: list[dict], day: str, fx, est: dict[str, dict]) -> None:
    """SEC(없으면 야후) 재무와 야후 추정치를 붙인다. 네이버 PER·PBR 이 통화가 섞여 크게 어긋난 외국 기업은 공시로 다시 계산한다."""
    n = {}
    for r in recs:
        d, src = sec_us.live(r["code"], day)
        usd = fx.to_usd(d.get("cur"), day) if d else None
        x = sec_us.ratios(d, day, r["mcap_usd"], usd, r["sector"] == "금융", r["price"])
        n[src] = n.get(src, 0) + 1
        r.update(fscore=x["fscore"], masters=x["masters"], debt_ratio=None if r["sector"] == "금융" else x["debt_ratio"], fcfy=x["fcfy"],
                 fin_src=src, fin_year=x["fin_year"], fin_cur=(d or {}).get("cur"))
        r["_fin"] = (d or {}).get("rows") or []
        usd_co = r["fin_cur"] == "USD"
        for k, own, mine in (("per", "ep", x["ep"]), ("pbr", "bp", x["bp"])):
            nav = 1 / r[k] if (r.get(k) or 0) > 0 else None
            fresh = x["ttm"] or k == "pbr"                       # 이익은 최근 네 분기 공시가 있을 때만 SEC 가 더 새 숫자다
            ok = nav is not None and (usd_co or mine is None or mine <= 0 or 0.25 < nav / mine < 4)   # 네이버 값은 통화가 섞여 틀릴 때가 있다
            v = mine if mine is not None and (fresh or not ok) else nav
            r[own] = v
            r[k] = 1 / v if v and v > 0 else None
        for k in ("roa", "margin"):
            if r.get(k) is None:
                r[k] = x[k]
        g = sec_us.growth_asof(d, day) if x["ttm"] else {}
        r.update({k: v for k, v in g.items() if v is not None})      # 분기 매출도 공시가 있으면 공시로(백테스트와 같은 계산)
        e = est.get(r["code"]) or {}
        r.update({k: e.get(k) for k in ("fwd_rev_g", "fwd_eps_g", "rev90")}, n_est=e.get("n"), est_at=e.get("at"),
                 fwd_per=r["price"] / e["fwd_eps"] if e.get("cur") == "USD" and (e.get("fwd_eps") or 0) > 0 else None)
    log.info("해외 재무 출처: %s · 추정치 %d/%d", n, sum(1 for r in recs if r["est_at"]), len(recs))


def fetch_fx(sess=None) -> dict:
    js = _js("/marketindex/exchange/FX_USDKRW")
    js = js.get("exchangeInfo") or js
    return {"usdkrw": to_num(js.get("closePrice")), "change_pct": to_num(js.get("fluctuationsRatio")), "at": js.get("localTradedAt")}


def collect(cfg: dict, workers: int = 8, extra: list[str] = ()) -> dict:
    """extra: 시총이 기준보다 작아도 자료를 받아 둘 종목(초고수익형 순위표, AI 추천). 점수는 매기지만 점수로 담지는 않는다(extra=True)"""
    o = cfg["overseas"]
    L = fetch_listing(min_busd=o["min_mcap_busd"])
    uni = pick_universe(L, o["min_mcap_busd"])
    miss = set(extra) - {u["code"] for u in uni}
    if miss:
        found = {x["code"]: x for x in reversed(L if all(any(x["code"] == c for x in L) for c in miss) else fetch_listing()) if x["code"] in miss and x["type"] == "stock"}
        uni += [{**x, "group": company_key(x["eng"]), "extra": True} for x in found.values()]
    fx = fetch_fx()
    if not fx["usdkrw"]:
        raise RuntimeError("환율을 받지 못함")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        got = list(ex.map(fetch_one, uni))
    bad = [r for r in got if not r["ok"]]
    log.info("해외: 후보 %d종목 · 실패 %d %s", len(uni), len(bad), [(r["code"], r["err"]) for r in bad[:3]])
    recs = [derive(r, 1 - cfg["target"]["consensus_haircut"]) for r in got if r["ok"]]
    if len(recs) < 50:
        raise RuntimeError(f"해외 종목이 {len(recs)}개뿐")
    for r in recs:
        r["mcap_eok"], r["small"] = r["mcap_usd"] * fx["usdkrw"] / 1e8, r["mcap_usd"] < o["big_mcap_busd"] * 1e9
    today, codes = now_kst(), [r["code"] for r in recs]
    try:      # 하루에 220종목씩 돌아가며 새 공시 확인(나흘이면 한 바퀴). 실패해도 저장해 둔 공시를 쓴다
        sec_us.refresh(codes, today, max_age=4, budget=220)
        sec_us.fill_yahoo(codes, today)
    except Exception as e:  # noqa: BLE001
        log.warning("SEC 갱신 실패(저장해 둔 공시 사용): %s", e)
    try:
        est = yahoo_us.fetch_all([r["code"] for r in recs if not r["small"]], today, rest=[r["code"] for r in recs if r["small"]])
    except Exception as e:  # noqa: BLE001
        log.warning("야후 추정치 실패: %s", e)
        est = {}
    enrich(recs, today.strftime("%Y-%m-%d"), sec_us.FX(session()), est)
    add_growth_and_quality(recs)
    spx = fetch_daily(".INX", 420, index=True)
    try:
        ndq = fetch_daily(".IXIC", 420, index=True)
    except Exception as e:  # noqa: BLE001
        log.warning("나스닥 지수 실패: %s", e)
        ndq = []
    return {"recs": recs, "fx": fx, "spx": spx, "ndq": ndq}


FIELDS = ("code", "rcode", "name", "eng", "exchange", "sector", "industry", "price", "change_pct", "price_time", "mcap_usd", "per", "pbr", "roe",
          "margin", "rev_g", "q_rev_g", "qoq_rev", "q_g", "loss", "new_listing", "ret_3m", "ret_12m", "vol_annual", "consensus", "target", "cons_date", "summary", "pick",
          "extra", "small", "gap200", "pre_gate", "weight_pct", "weight_why", "plan", "thesis", "bucket", "fwd_rev_g", "fwd_eps_g", "rev90", "n_est", "est_at", "fwd_per", "fcfy", "debt_ratio",
          "fin_src", "fin_year")


def brief(r: dict) -> dict:
    d = {k: r.get(k) for k in FIELDS}
    d["upside_pct"] = r["score"]["upside_pct"]
    d.update({k: r["score"].get(k) for k in ("grade", "grade_emoji", "grade_label", "why")})
    cl = [x[4] for x in r.get("_daily") or []][-63:]
    d["spark"] = cl[::3]
    d["fscore"] = [r["fscore"]["score"], r["fscore"]["known"]] if r.get("fscore") else None
    d["masters"] = [r["masters"]["met"], r["masters"]["known"]] if r.get("masters") else None
    return d


def detail(r: dict) -> dict:
    """종목 화면을 열 때만 받는 자료: 점검표 항목별 결과 · 연도별 재무 · 1년 일봉"""
    keep = ("year", "end", "revenue", "op", "ni_parent", "ocf", "capex", "dps", "equity_parent", "liabilities")
    return {"code": r["code"], "process": r.get("process"), "masters": r.get("masters"), "fscore": r.get("fscore"), "fin_cur": r.get("fin_cur"), "fin_src": r.get("fin_src"),
            "fin": [{k: x.get(k) for k in keep} for x in r.get("_fin") or []], "chart": (r.get("_daily") or [])[-252:]}


def live_quotes(min_busd: float = 10) -> dict:
    """장중 시세용: {심볼: [가격, 등락률]} + 장 상태. 시총 기준(설정의 overseas.min_mcap_busd 와 같게)을 넘는 회사와, 작아도 초고수익형 후보에 든 적 있는 종목"""
    from . import hot
    L, busy = fetch_listing(min_busd=min_busd), set(hot.load_codes())
    big = pick_universe(L, min_busd)
    got = {x["code"] for x in big}
    lst = big + [x for x in L if x["code"] in busy and x["code"] not in got and x["type"] == "stock" and x["price"]]
    return {"q": {x["code"]: [x["price"], x["change_pct"]] for x in lst}, "status": lst[0]["status"] if lst else None,
            "traded_at": max((x["price_time"] or "" for x in lst), default=None)}
