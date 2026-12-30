"""투자 대가 점검표: 그레이엄(방어적 투자자 8개)·버핏(7개)·린치(6개) 기준을 DART 사업보고서 숫자로 하나씩 잰다.

기준과 계산은 day-trader-skill-kr (sinkytiger, MIT License, Copyright (c) 2026 Jake Schincariol)의
trader-kr-masters/masters.py 를 그대로 옮겼다(그 원본은 그레이엄 『현명한 투자자』와 virattt/ai-hedge-fund(MIT)를 참고).
바꾼 점: 행 목록은 collector.fin_history.rows_of() 에서 오고, 시가총액은 수집 시점의 값을 쓴다.
버핏 B7(5년 전 시가총액 필요)은 시가총액 이력이 있을 때만 잰다.
매수·매도 신호가 아니라 '몇 개 기준을 충족하나'만 센다.
"""
from __future__ import annotations

CUR = {"KRW": "원", "USD": "달러", "EUR": "유로", "TWD": "대만달러", "JPY": "엔", "GBP": "파운드", "CHF": "스위스프랑", "CNY": "위안",
       "CAD": "캐나다달러", "DKK": "덴마크크로네", "BRL": "헤알", "INR": "루피", "MXN": "페소", "SEK": "스웨덴크로나", "NOK": "노르웨이크로네"}


def won(x):
    if x is None:
        return "-"
    a = abs(x)
    if a >= 1e12:
        return "%.1f조" % (x / 1e12)
    if a >= 1e8:
        return "%.0f억" % (x / 1e8)
    return "{:,.0f}".format(x)


def pct(x, nd=1):
    return "-" if x is None else "%.*f%%" % (nd, 100.0 * x)


def ratio(a, b):
    return a / b if a is not None and b not in (None, 0) else None


def cagr(a, b, years):
    if a is None or b is None or a <= 0 or b <= 0 or years <= 0:
        return None
    return (b / a) ** (1.0 / years) - 1.0


def avg(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def derive(rows):
    """연도별 숫자에 ROE, 이익률, 부채비율, 유동비율, FCF 를 더한다."""
    out = []
    for i, r in enumerate(rows):
        d = dict(r)
        prev = rows[i - 1] if i and rows[i - 1]["year"] == r["year"] - 1 else None
        eq = r.get("equity_parent")
        base = avg([eq, prev.get("equity_parent")]) if prev else eq
        d["roe"] = ratio(r.get("ni_parent"), base) if base and base > 0 else None
        d["op_margin"] = ratio(r.get("op"), r.get("revenue"))
        d["net_margin"] = ratio(r.get("ni_parent"), r.get("revenue"))
        d["debt_ratio"] = ratio(r.get("liabilities"), r.get("equity")) if (r.get("equity") or 0) > 0 else None
        d["current_ratio"] = ratio(r.get("current_assets"), r.get("current_liabilities"))
        d["fcf"] = (r["ocf"] - r["capex"]) if r.get("ocf") is not None and r.get("capex") is not None else None
        out.append(d)
    return out


def crit(cid, label, value, rule, ok, note=""):
    return {"id": cid, "label": label, "value": value, "rule": rule, "ok": ok, "note": note}


# ---------------------------------------------------------------- 그레이엄 (방어적 투자자)

def graham(rows, mk, cur="KRW", usd=None):
    """cur: 재무제표 통화, usd: 그 통화 1단위 = 몇 달러(원화면 필요 없음)"""
    last = rows[-1]
    n = len(rows)
    ni = [r.get("ni_parent") for r in rows]
    cap = (mk or {}).get("mktcap")
    out = []
    rev = last.get("revenue")
    krw = cur == "KRW"
    out.append(crit("G1", "규모", "매출 %s %s" % (won(rev), CUR.get(cur, cur)), "매출 1조 원 이상" if krw else "매출 10억 달러 이상",
                    None if rev is None or not (krw or usd) else rev >= 1e12 if krw else rev * usd >= 1e9, "원래 기준은 1971년 미국 매출 1억 달러"))
    cr = last.get("current_ratio")
    fin_note = "유동·비유동 구분이 없는 재무제표 (금융업 등)" if last.get("current_assets") is None else ""
    out.append(crit("G2", "유동비율", "-" if cr is None else "%.2f" % cr, "2.0 이상", None if cr is None else cr >= 2.0,
                    fin_note))
    wc = (last["current_assets"] - last["current_liabilities"]) if cr is not None else None
    ncl = last.get("noncurrent_liabilities")
    out.append(crit("G3", "장기 부채", "비유동부채 %s / 순유동자산 %s" % (won(ncl), won(wc)), "비유동부채 <= 순유동자산",
                    None if wc is None or ncl is None else ncl <= wc,
                    fin_note or "원래는 장기 부채. 여기서는 비유동부채 전체로 봐서 더 엄격하다"))
    known = [x for x in ni if x is not None]
    losses = sum(1 for x in known if x <= 0)
    out.append(crit("G4", "이익 안정", "%d년 중 적자 %d년" % (len(known), losses), "자료 있는 모든 해 흑자",
                    None if len(known) < 5 else losses == 0, "원래 10년. 자료는 " + ("2015년부터(DART)" if krw else "2013년부터(SEC)")))
    dps = [r.get("dps") for r in rows if r.get("dps") is not None]
    out.append(crit("G5", "배당 기록", "%d년 중 배당 %d년" % (len(dps), sum(1 for x in dps if x > 0)),
                    "자료 있는 모든 해 현금배당", None if len(dps) < 5 else all(x > 0 for x in dps), "원래 20년"))
    g6 = None
    val = "-"
    if n >= 6 and all(x is not None for x in ni[:3] + ni[-3:]):
        a, b = avg(ni[:3]), avg(ni[-3:])
        val = "앞 3년 평균 %s -> 최근 3년 평균 %s" % (won(a), won(b))
        g6 = a > 0 and b >= a * 4.0 / 3.0
    out.append(crit("G6", "이익 성장", val, "최근 3년 평균이 첫 3년 평균의 4/3 이상", g6,
                    "원래 10년 사이 1/3 이상. 여기서는 자료 기간 (%d년)" % n))
    e3 = avg(ni[-3:])
    per3 = ratio(cap, e3) if e3 and e3 > 0 else None
    out.append(crit("G7", "PER (3년 평균 이익)", "-" if per3 is None else "%.1f" % per3, "15 이하",
                    None if per3 is None else per3 <= 15, "" if cap else "시가총액 없음 (KRX 키)"))
    pbr = ratio(cap, last.get("equity_parent")) if (last.get("equity_parent") or 0) > 0 else None
    ok8 = None if pbr is None else (pbr <= 1.5 or (per3 is not None and per3 * pbr <= 22.5))
    out.append(crit("G8", "PBR", "-" if pbr is None else "%.2f (PER x PBR %s)" % (
        pbr, "-" if per3 is None else "%.1f" % (per3 * pbr)), "1.5 이하, 또는 PER x PBR 22.5 이하", ok8))
    return out


# ---------------------------------------------------------------- 버핏

def buffett(rows, mk, mk_start):
    last = rows[-1]
    roe = [r.get("roe") for r in rows if r.get("roe") is not None]
    out = []
    a = avg(roe)
    out.append(crit("B1", "자기자본이익률 (평균)", "%s (%d년)" % (pct(a), len(roe)), "15% 이상",
                    None if len(roe) < 3 else a >= 0.15, "지배주주 순이익 / 평균 지배주주 자본"))
    lo = min(roe) if roe else None
    out.append(crit("B2", "자기자본이익률 (가장 낮은 해)", pct(lo), "10% 아래로 내려간 해 없음",
                    None if len(roe) < 3 else lo >= 0.10))
    om = [r.get("op_margin") for r in rows]
    ok3, val = None, "-"
    if len(om) >= 6 and None not in om[:3] + om[-3:]:
        x, y = avg(om[:3]), avg(om[-3:])
        val = "첫 3년 %s -> 최근 3년 %s" % (pct(x), pct(y))
        ok3 = y >= x
    out.append(crit("B3", "영업이익률", val, "최근 3년 평균 >= 첫 3년 평균 (유지·개선)", ok3))
    dr = last.get("debt_ratio")
    out.append(crit("B4", "부채비율", pct(dr, 0), "100% 이하", None if dr is None else dr <= 1.0,
                    "부채총계 / 자본총계. 금융업은 높게 나온다"))
    fcf = [r.get("fcf") for r in rows if r.get("fcf") is not None]
    pos = sum(1 for x in fcf if x > 0)
    out.append(crit("B5", "잉여현금흐름", "%d년 중 플러스 %d년" % (len(fcf), pos), "80% 이상의 해에서 플러스",
                    None if len(fcf) < 3 else pos >= 0.8 * len(fcf), "영업활동현금흐름 - 유형자산 취득"))
    eqs = [(r["year"], r.get("equity_parent")) for r in rows if (r.get("equity_parent") or 0) > 0]
    g = cagr(eqs[0][1], eqs[-1][1], eqs[-1][0] - eqs[0][0]) if len(eqs) >= 2 else None
    out.append(crit("B6", "장부가치 성장", "지배주주 자본 연 %s" % pct(g), "연 10% 이상", None if g is None else g >= 0.10,
                    "증자·자사주 매입도 섞여 있다"))
    tail = rows[-5:]
    ok7, val = None, "-"
    if mk and mk_start and len(tail) == 5 and all(r.get("ni_parent") is not None for r in tail):
        kept = sum(r["ni_parent"] - (r.get("div_total") or 0.0) for r in tail)
        rise = mk["mktcap"] - mk_start["mktcap"]
        val = "유보이익 %s, 시가총액 증가 %s (%s -> %s)" % (won(kept), won(rise), mk_start["date"], mk["date"])
        ok7 = kept > 0 and rise >= kept
    out.append(crit("B7", "유보이익 1원당 시가총액", val, "최근 5년 유보이익보다 시가총액이 더 늘었음", ok7,
                    "유보이익 = 지배주주 순이익 - 현금배당금총액"))
    return out


def buffett_info(rows, mk):
    cap = (mk or {}).get("mktcap")
    f3 = avg([r.get("fcf") for r in rows[-3:]])
    e = rows[-1].get("ni_parent")
    return {"fcf_yield": ratio(f3, cap), "earnings_yield": ratio(e, cap)}


# ---------------------------------------------------------------- 린치

def lynch_kind(rows):
    """(유형, 순이익 연복리 성장률, 그 햇수). 최근 5년 (자료가 짧으면 자료 기간)."""
    ni = [r.get("ni_parent") for r in rows]
    known = [x for x in ni if x is not None]
    flips = sum(1 for a, b in zip(known, known[1:]) if (a > 0) != (b > 0))
    if len(known) >= 2 and known[-2] <= 0 < known[-1]:
        return "회생 (적자에서 흑자로)", None, 0
    if flips >= 2:
        return "경기순환·불규칙 (흑자와 적자가 %d번 바뀜)" % flips, None, 0
    a = rows[-6] if len(rows) >= 6 else rows[0]
    n = rows[-1]["year"] - a["year"]
    g = cagr(a.get("ni_parent"), rows[-1].get("ni_parent"), n)
    if g is None:
        return "알 수 없음 (적자가 섞임)", None, n
    for lo, word in ((0.20, "고성장"), (0.10, "우량 성장"), (0.0, "저성장")):
        if g >= lo:
            return "%s (순이익 %d년 연 %s)" % (word, n, pct(g)), g, n
    return "이익 감소 (순이익 %d년 연 %s)" % (n, pct(g)), g, n


def lynch(rows, mk):
    kind, g, gy = lynch_kind(rows)
    last = rows[-1]
    cap = (mk or {}).get("mktcap")
    per = ratio(cap, last.get("ni_parent")) if (last.get("ni_parent") or 0) > 0 else None
    out = []
    peg = per / (100.0 * g) if per is not None and g and g > 0 else None
    out.append(crit("L1", "PEG", "-" if peg is None else "%.2f (PER %.1f / 성장 %.1f)" % (peg, per, 100 * g), "1 이하",
                    None if peg is None else peg <= 1.0, "성장은 순이익 %d년 연복리" % gy if gy else ""))
    dy = ratio(last.get("dps"), (mk or {}).get("price"))
    dpeg = (100.0 * (g + (dy or 0.0))) / per if per is not None and g is not None and g > 0 else None
    out.append(crit("L2", "배당 더한 성장 / PER", "-" if dpeg is None else "%.2f (배당수익률 %s)" % (dpeg, pct(dy)),
                    "1 이상 (린치: 2 면 아주 좋음)", None if dpeg is None else dpeg >= 1.0))
    t = rows[-6:] if len(rows) >= 6 else rows
    yrs = t[-1]["year"] - t[0]["year"]
    rg = cagr(t[0].get("revenue"), t[-1].get("revenue"), yrs)
    m0, m1 = t[0].get("op_margin"), t[-1].get("op_margin")
    ok3 = None if rg is None or m0 is None or m1 is None else (rg > 0 and m1 >= m0)
    out.append(crit("L3", "매출이 이익으로", "매출 연 %s, 영업이익률 %s -> %s" % (pct(rg), pct(m0), pct(m1)),
                    "매출이 늘고 영업이익률이 %d년 전보다 낮지 않음" % yrs, ok3))
    ok4, val = None, "재고 없음"
    if len(rows) >= 2 and rows[-2].get("inventories") and last.get("inventories") is not None:
        ig = last["inventories"] / rows[-2]["inventories"] - 1
        sg = ratio(last.get("revenue"), rows[-2].get("revenue"))
        sg = sg - 1 if sg is not None else None
        val = "재고 %s, 매출 %s (전년 대비)" % (pct(ig), pct(sg))
        ok4 = None if sg is None else ig <= sg
    out.append(crit("L4", "재고", val, "재고 증가율 <= 매출 증가율", ok4, "재고가 매출보다 빨리 늘면 경고"))
    nl = ratio(last.get("noncurrent_liabilities"), last.get("equity")) if (last.get("equity") or 0) > 0 else None
    out.append(crit("L5", "부채", "비유동부채 / 자본 %s" % pct(nl, 0), "33% 이하", None if nl is None else nl <= 1 / 3.0,
                    "린치의 '자본 75 : 부채 25'. 장기 차입 대신 비유동부채 전체로 봄"))
    ni = [r.get("ni_parent") for r in rows[-6:]]
    ups = [b > a for a, b in zip(ni, ni[1:]) if a is not None and b is not None]
    out.append(crit("L6", "이익 꾸준히 증가", "%d번 중 %d번 증가" % (len(ups), sum(ups)), "최근 5번 중 4번 이상 전년보다 증가",
                    None if len(ups) < 5 else sum(ups) >= 4))
    return kind, out


def summary(cs):
    ok = sum(1 for c in cs if c["ok"] is True)
    no = sum(1 for c in cs if c["ok"] is False)
    na = sum(1 for c in cs if c["ok"] is None)
    return {"total": len(cs), "met": ok, "not_met": no, "no_data": na}




def check(rows: list[dict], mktcap: float | None, price: float | None, mk_start: dict | None = None, cur: str = "KRW",
          usd: float | None = None) -> dict | None:
    """rows: 연도순(가장 최근이 끝). 3년 미만이면 None. mktcap·price 는 rows 와 같은 통화."""
    if not rows or len(rows) < 3:
        return None
    rs = derive(rows)
    mk = {"mktcap": mktcap, "price": price} if mktcap else None
    g = graham(rs, mk, cur, usd)
    b = buffett(rs, mk, mk_start)
    kind, ly = lynch(rs, mk)
    out = {"years": [rs[0]["year"], rs[-1]["year"]], "graham": {"items": g, **summary(g)},
           "buffett": {"items": b, **summary(b)}, "lynch": {"items": ly, "kind": kind, **summary(ly)}}
    met = sum(out[k]["met"] for k in ("graham", "buffett", "lynch"))
    known = sum(out[k]["met"] + out[k]["not_met"] for k in ("graham", "buffett", "lynch"))
    out["met"], out["known"] = met, known
    out["ratio"] = met / known if known else None
    out["fcf_yield"] = buffett_info(rs, mk)["fcf_yield"] if mk else None
    return out


def fscore(rows: list[dict]) -> dict | None:
    """피오트로스키 F-스코어(9개 중 자료로 잴 수 있는 것만). 최근 두 해가 필요하다."""
    if len(rows) < 2:
        return None
    rs = derive(rows)
    c, p = rs[-1], rs[-2]
    def roa(r):
        return ratio(r.get("ni_parent"), r.get("assets"))
    tests = []
    def t(name, ok):
        tests.append({"name": name, "ok": ok})
    t("ROA 흑자", None if roa(c) is None else roa(c) > 0)
    t("영업현금흐름 흑자", None if c.get("ocf") is None else c["ocf"] > 0)
    t("ROA 개선", None if roa(c) is None or roa(p) is None else roa(c) > roa(p))
    t("현금흐름 > 순이익(이익의 질)", None if c.get("ocf") is None or c.get("ni_parent") is None else c["ocf"] > c["ni_parent"])
    lv = lambda r: ratio(r.get("noncurrent_liabilities"), r.get("assets"))  # noqa: E731
    t("장기부채 비율 감소", None if lv(c) is None or lv(p) is None else lv(c) <= lv(p))
    t("유동비율 개선", None if c.get("current_ratio") is None or p.get("current_ratio") is None
      else c["current_ratio"] > p["current_ratio"])
    gm = lambda r: ratio(r.get("gross_profit"), r.get("revenue"))  # noqa: E731
    t("매출총이익률 개선", None if gm(c) is None or gm(p) is None else gm(c) > gm(p))
    at = lambda r: ratio(r.get("revenue"), r.get("assets"))  # noqa: E731
    t("자산회전율 개선", None if at(c) is None or at(p) is None else at(c) > at(p))
    ok = sum(1 for x in tests if x["ok"] is True)
    known = sum(1 for x in tests if x["ok"] is not None)
    return {"score": ok, "known": known, "tests": tests, "year": c["year"]}
