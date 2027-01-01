"""내 포트폴리오(site/data/my_portfolio.json) 분석: 평가액·손익, 첫 화면의 기본형과의 차이, 리스크 점검.

입력 형식
{
  "updated": "2026-12-25",
  "cash_krw": 5000000,                      # 예수금·CMA 등(선택)
  "holdings": [ {"code": "005930", "name": "삼성전자", "qty": 10, "avg_price": 71000, "note": "토스"} ]
}
종목코드(6자리)가 있으면 그것을, 없으면 이름으로 전체 목록에서 찾는다. ETF 등 분석 대상 밖 종목은 시세만 붙인다.
"""
from __future__ import annotations

import math

from .util import log


def _hhi_n(ws: list[float]) -> float | None:
    s = sum(ws)
    if s <= 0:
        return None
    h = sum((w / s) ** 2 for w in ws)
    return 1 / h if h else None


def resolve(holdings: list[dict], listing_by_name: dict, listing_by_code: dict) -> list[dict]:
    out = []
    for h in holdings or []:
        code = str(h.get("code") or "").strip().zfill(6) if str(h.get("code") or "").strip() else ""
        if not code and h.get("name"):
            it = listing_by_name.get(str(h["name"]).replace(" ", ""))
            code = it["code"] if it else ""
        nm = h.get("name") or (listing_by_code.get(code) or {}).get("name") or code
        out.append({"code": code, "name": nm, "qty": float(h.get("qty") or 0), "avg_price": h.get("avg_price"),
                    "note": h.get("note")})
    return out


def analyze(my: dict, holdings: list[dict], recs_by_code: dict, extra: dict, port: dict, cash: dict,
            risk_series: dict, index_closes: dict | None) -> dict:
    """holdings: resolve() 결과. extra: 분석 대상 밖 종목 {code: {price, sector, name, daily}}.
    risk_series: {code: {date: close}} (1년). index_closes: {date: close} (코스피)."""
    import numpy as np

    rows, flags = [], []
    total_stock = 0.0
    for h in holdings:
        r = recs_by_code.get(h["code"])
        ex = extra.get(h["code"]) or {}
        price = (r or {}).get("price") or ex.get("price")
        val = price * h["qty"] if price else None
        cost = h["avg_price"] * h["qty"] if h.get("avg_price") else None
        sc = (r or {}).get("score") or {}
        pl = (r or {}).get("plan") or {}
        row = {"code": h["code"], "name": h["name"], "qty": h["qty"], "avg_price": h.get("avg_price"), "price": price,
               "value": val, "cost": cost, "pnl": (val - cost) if (val is not None and cost) else None,
               "pnl_pct": (val / cost - 1) * 100 if (val is not None and cost) else None,
               "sector": (r or {}).get("sector") or ex.get("sector") or "기타",
               "group": (r or {}).get("group"), "in_universe": bool(r), "is_etf": ex.get("is_etf", False),
               "grade": sc.get("grade"), "grade_emoji": sc.get("grade_emoji"), "grade_label": sc.get("grade_label"), "total": sc.get("total"), "rank": (r or {}).get("rank"),
               "reason": sc.get("reason"), "rec_weight": (r or {}).get("weight_pct") or 0.0,
               "stop": pl.get("stop"), "tp1": pl.get("tp1"), "target": (r or {}).get("target"),
               "falling_knife": sc.get("falling_knife"), "is_holdco": (r or {}).get("is_holdco"),
               "gate": None, "note": h.get("note")}
        if r and r.get("_gate"):
            row["gate"] = r["_gate"]
        rows.append(row)
        total_stock += val or 0
    cash_krw = float(my.get("cash_krw") or 0)
    total = total_stock + cash_krw
    for x in rows:
        x["weight"] = (x["value"] / total * 100) if (total and x["value"]) else 0.0

    # --- 집중도·섹터·그룹 --------------------------------------------------------
    eq = [x for x in rows if x["value"]]
    eq_tot = sum(x["value"] for x in eq) or 1
    sec: dict[str, float] = {}
    grp: dict[str, float] = {}
    for x in eq:
        sec[x["sector"]] = sec.get(x["sector"], 0) + x["value"] / total * 100
        if x["group"]:
            grp[x["group"]] = grp.get(x["group"], 0) + x["value"] / total * 100
    eff_n = _hhi_n([x["value"] for x in eq])
    top1 = max((x["weight"] for x in eq), default=0)
    cash_pct = cash_krw / total * 100 if total else 0
    rec_cash = cash.get("cash_pct")

    # --- 1년 위험(현재 비중을 과거에 들고 있었다고 가정) ---------------------------
    risk = {}
    codes = [x["code"] for x in eq if x["code"] in risk_series]
    if codes:
        dates = sorted(set.intersection(*[set(risk_series[c]) for c in codes]))[-251:]
        if len(dates) >= 120:
            px = np.array([[risk_series[c][d] for d in dates] for c in codes], dtype=float)
            ret = np.diff(px, axis=1) / px[:, :-1]
            w = np.array([next(x["value"] for x in eq if x["code"] == c) for c in codes]) / total
            pr = w @ ret  # 현금 0% 수익 가정
            risk["vol_pct"] = round(float(np.std(pr) * math.sqrt(252) * 100), 1)
            nav = np.cumprod(1 + pr)
            peak = np.maximum.accumulate(nav)
            risk["mdd_pct"] = round(float((nav / peak - 1).min() * 100), 1)
            risk["ret_1y_pct"] = round(float((nav[-1] - 1) * 100), 1)
            if index_closes and all(d in index_closes for d in dates):
                ix = np.array([index_closes[d] for d in dates], dtype=float)
                ir = np.diff(ix) / ix[:-1]
                var = float(np.var(ir))
                risk["beta"] = round(float(np.cov(pr, ir)[0, 1] / var), 2) if var else None
                inav = np.cumprod(1 + ir)
                risk["kospi_ret_1y_pct"] = round(float((inav[-1] - 1) * 100), 1)
            if len(codes) >= 2:
                C = np.corrcoef(ret)
                pairs = []
                for i in range(len(codes)):
                    for j in range(i + 1, len(codes)):
                        pairs.append((float(C[i, j]), codes[i], codes[j]))
                pairs.sort(reverse=True)
                nm = {x["code"]: x["name"] for x in rows}
                risk["top_corr"] = [{"a": nm[a], "b": nm[b], "corr": round(c, 2)} for c, a, b in pairs[:3]]
            risk["days"] = len(dates) - 1

    # --- 추천과 비교 ---------------------------------------------------------------
    rec_codes = set(port.get("core", [])) | set(port.get("satellite", []))
    held = {x["code"] for x in rows}
    rec_sec = {d["sector"]: d["pct"] for d in port.get("sectors", [])}
    sec_cmp = []
    for k in sorted(set(sec) | set(rec_sec), key=lambda k: -(sec.get(k, 0) + rec_sec.get(k, 0))):
        sec_cmp.append({"sector": k, "mine": round(sec.get(k, 0), 1), "rec": round(rec_sec.get(k, 0), 1),
                        "diff": round(sec.get(k, 0) - rec_sec.get(k, 0), 1)})
    missing = [{"code": c, "name": recs_by_code[c]["name"], "rec_weight": recs_by_code[c].get("weight_pct"),
                "sector": recs_by_code[c].get("sector")} for c in rec_codes - held if c in recs_by_code]
    missing.sort(key=lambda m: -(m["rec_weight"] or 0))

    # --- 리스크 점검(높음 → 낮음) --------------------------------------------------
    def flag(level, title, text, code=None):
        flags.append({"level": level, "title": title, "text": text, "code": code})

    cap1 = (port.get("caps") or {}).get("코어", 20)
    for x in sorted(eq, key=lambda x: -x["weight"]):
        if x["weight"] > cap1:
            flag("high", "한 종목 쏠림", f"{x['name']} {x['weight']:.1f}% — 기본형의 한 종목 상한 {cap1:.0f}% 초과", x["code"])
        if x["stop"] and x["price"] and x["price"] < x["stop"]:
            flag("high", "손절선 아래", f"{x['name']} 현재가 {x['price']:,.0f} < 손절가 {x['stop']:,.0f}", x["code"])
        if x["grade"] == "red":
            flag("high", "🔴 비쌈", f"{x['name']} — {x['reason'] or '목표가까지 남은 폭이 없음'}", x["code"])
        elif x["grade"] == "white" and x["in_universe"]:
            flag("mid", f"⚪ {x['grade_label']}", f"{x['name']} — {x['reason'] or '지금 더 살 근거는 약함'}", x["code"])
        if x.get("gate"):
            flag("mid", "재무 관문 미통과", f"{x['name']} — {x['gate']}", x["code"])
        if x["falling_knife"]:
            flag("mid", "하락 추세", f"{x['name']} — 3개월 급락 + 200일선 아래", x["code"])
        if x["tp1"] and x["price"] and x["price"] >= x["tp1"]:
            flag("low", "1차 익절 구간", f"{x['name']} 현재가가 1차 익절가 {x['tp1']:,.0f} 이상 — 1/3 차익 실현 검토", x["code"])
        if x["is_holdco"]:
            flag("low", "지주사", f"{x['name']} — 지주 할인이 잘 안 풀림", x["code"])
        if not x["in_universe"] and not x["is_etf"]:
            flag("low", "분석 대상 밖", f"{x['name']} — 시총·거래대금 기준 미달 등으로 점수 없음", x["code"])
    eq_pct = 100 - cash_pct
    for k, v in sec.items():
        if eq_pct > 0 and v / eq_pct * 100 > 40 and k != "기타":
            flag("high", "섹터 쏠림", f"{k} {v:.1f}% (주식의 {v / eq_pct * 100:.0f}%) — 기본형 기준 40% 초과")
    for k, v in grp.items():
        n = sum(1 for x in eq if x["group"] == k)
        if n >= 2:
            flag("mid", "같은 그룹 중복", f"{k} 그룹 {n}종목 {v:.1f}% — 지주사·계열사는 같이 움직임")
    if eff_n is not None and len(eq) >= 2 and eff_n < 4:
        flag("mid", "분산 부족", f"비중으로 본 실질 종목 수 {eff_n:.1f}개 (보유 {len(eq)}종목)")
    if rec_cash is not None and total:
        d = cash_pct - rec_cash
        if d < -10:
            flag("high" if d < -25 else "mid", "현금 부족",
                 f"현금 {cash_pct:.0f}% vs 권장 {rec_cash:.0f}% — 하락장에 추가 매수할 여력이 적음")
        elif d > 15:
            flag("low", "현금 과다", f"현금 {cash_pct:.0f}% vs 권장 {rec_cash:.0f}%")
    rv = (port.get("risk") or {}).get("vol_pct_total")
    if risk.get("vol_pct") and rv and risk["vol_pct"] > rv * 1.3:
        flag("mid", "변동성 높음", f"내 포트폴리오 연 변동성 {risk['vol_pct']}% vs 기본형 {rv}%")
    if risk.get("beta") and risk["beta"] > 1.3:
        flag("mid", "시장보다 크게 출렁임", f"코스피 대비 베타 {risk['beta']}")
    order = {"high": 0, "mid": 1, "low": 2}
    flags.sort(key=lambda f: order[f["level"]])

    log.info("내 포트폴리오: %d종목 · 평가 %.0f원 · 점검 %d건", len(rows), total, len(flags))
    return {"updated": my.get("updated"), "total": total, "stock_value": total_stock, "cash_krw": cash_krw,
            "cash_pct": round(cash_pct, 1), "rec_cash_pct": rec_cash, "eff_n": round(eff_n, 1) if eff_n else None,
            "top1_pct": round(top1, 1), "holdings": sorted(rows, key=lambda x: -(x["value"] or 0)),
            "sectors": sec_cmp, "missing": missing[:8], "overlap": sorted(held & rec_codes), "risk": risk,
            "flags": flags, "rec_vol_pct": rv}
