"""백테스트: '지금 사이트가 쓰는 종목 선정·비중·현금 규칙'을 과거 월말마다 다시 돌려 본다.

무엇을 재현하나
- 선정: 같은 품질 관문(DART F-스코어·대가 기준·순손실·FCF·부채), 같은 코어/새틀라이트·그룹·섹터 규칙,
  같은 보유 유지 가산(hold_bonus), 같은 위험 균형 비중 — strategy.portfolio_weights 를 그대로 호출한다.
- 현금: 같은 cash_policy (코스피 60·120일선, 12개월 절대모멘텀, FRED 하이일드·미국 10년물).
무엇을 못 하나 (그래서 점수를 바꿔 쓴다)
- 증권사 목표가·예상 EPS 는 과거 시점 기록이 없다 → 업사이드·성장 대신 '공시 재무로 잰 가치'
  (이익수익률·장부가치/가격·FCF 수익률), 대가 기준·F-스코어, 순이익 성장, 가격 위치·변동성으로 점수를 낸다.

방법은 day-trader-skill-kr (MIT) /trader-kr-invest 를 따랐다:
- 재무는 '그날 접수돼 있던 사업보고서'만(시점 기준), 월말 리밸런싱, 매매 비용(수수료·세금·슬리피지) 차감,
- KRX_API_KEY 가 있으면 그 달 상장 전 종목(이후 상장폐지 포함)으로 → 생존편향 없음. 상장폐지는 0%/−100% 두 경우.
- 없으면 지금 상장 종목만(네이버 일봉) → 생존편향이 있어 결과가 실제보다 좋게 나온다(화면에 경고).
- 2016~2021 은 규칙을 만든 '설계 기간', 2022~ 는 '검증 기간'으로 나눠 따로 보여 준다.
배당은 빠진 가격 수익률이다(코스피 지수도 가격지수라 비교는 공정).
"""
from __future__ import annotations

import argparse
import bisect
import copy
import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from . import macro, market, masters, strategy, universe
from .dart import Dart
from .fin_history import Budget, FinHistory, rows_of, run_updates
from .groups import group_of
from .krx import KRX
from .util import clamp, log, now_kst, session

ROOT = Path(__file__).resolve().parents[1]
FIN_SECT = {"은행", "증권", "손해보험", "생명보험", "창업투자", "카드", "기타금융"}


# ------------------------------------------------------------------ 시세
def expand_offsets(variants: list[dict]) -> list[dict]:
    """몇 달에 한 번만 바꾸는 변형은 '어느 달에 바꾸느냐'의 운이 크다 → 시작 달을 모두 돌린다."""
    out = []
    for v in variants:
        n = v.get("rebalance_months", 1)
        out += [{**v, "id": f"{v['id']}#{k}", "offset": k} for k in range(n)] if 1 < n <= 12 else [v]
    return out


def collapse_offsets(results: dict) -> dict:
    """시작 달별 결과 중 연수익률이 가운데인 것을 대표로, 최저·최고를 range 로 남긴다."""
    out, groups = {}, {}
    for k, r in results.items():
        if "#" in k:
            groups.setdefault(k.split("#")[0], []).append(r)
            out.setdefault(k.split("#")[0], None)
        else:
            out[k] = r
    for g, rs in groups.items():
        rs.sort(key=lambda r: r["stats"].get("cagr") or 0)
        out[g] = {**rs[(len(rs) - 1) // 2], "range": [rs[0]["stats"]["cagr"], rs[-1]["stats"]["cagr"]],
                  "mdd_range": [min(r["stats"]["mdd"] for r in rs), max(r["stats"]["mdd"] for r in rs)]}
    return out


def month_ends(start: date, end: date) -> list[date]:
    out, d = [], date(start.year, start.month, 1)
    while d <= end:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        out.append(nxt - timedelta(days=1))
        d = nxt
    return out


def monthly_from_daily(daily: list[list], mes: list[date]) -> dict[str, float]:
    """{YYYY-MM: 그 달 마지막 거래일 종가}"""
    out = {}
    for r in daily:
        out[r[0][:7]] = r[4]
    keys = {m.strftime("%Y-%m") for m in mes}
    return {k: v for k, v in out.items() if k in keys}


def tax_rate(y: int) -> float:
    """증권거래세+농특세(매도 시). 대략 연도별 — 정확한 시행일 차이는 무시."""
    return 0.0025 if y <= 2020 else 0.0023 if y <= 2022 else 0.0020 if y == 2023 else 0.0018 if y == 2024 \
        else 0.0015 if y == 2025 else 0.0020


# ------------------------------------------------------------------ 점수(과거 시점에 쓸 수 있는 것만)
def pct_rank(vals: dict[str, float | None], higher_better=True) -> dict[str, float]:
    xs = sorted((v, k) for k, v in vals.items() if v is not None and math.isfinite(v))
    n = len(xs)
    out = {}
    for i, (v, k) in enumerate(xs):
        p = (i + 0.5) / n * 100 if n else 50
        out[k] = p if higher_better else 100 - p
    return out


def score_month(cands: list[dict], w: dict) -> None:
    """cands 각각에 total 을 단다. w: 가중치."""
    ep = pct_rank({c["code"]: c["ep"] for c in cands})
    bp = pct_rank({c["code"]: c["bp"] for c in cands})
    fy = pct_rank({c["code"]: c["fcfy"] for c in cands})
    gr = pct_rank({c["code"]: c["growth"] for c in cands})
    lv = pct_rank({c["code"]: c["vol"] for c in cands}, higher_better=False)
    for c in cands:
        k = c["code"]
        v = [x.get(k) for x in (ep, bp, fy) if x.get(k) is not None]
        value = sum(v) / len(v) if v else 30
        ms, fs = c["masters"], c["fscore"]
        q = []
        if ms and ms.get("ratio") is not None:
            q.append(ms["ratio"] * 100)
        if fs and fs.get("known"):
            q.append(fs["score"] / fs["known"] * 100)
        quality = sum(q) / len(q) if q else 30
        growth = gr.get(k, 30)
        pr = []
        if c["range_pos"] is not None:
            pr.append((1 - c["range_pos"]) * 100)
        if lv.get(k) is not None:
            pr.append(lv[k])
        price_risk = sum(pr) / len(pr) if pr else 30
        tot = w["value"] * value + w["quality"] * quality + w["growth"] * growth + w["price_risk"] * price_risk
        tot /= sum(w.values())
        if c["knife"]:
            tot -= 3
        c["total"] = round(tot, 1)


# ------------------------------------------------------------------ 성과 지표
def stats(navs: list[float], rets: list[float], rf_m: float, bench_rets: list[float] | None = None) -> dict:
    n = len(rets)
    if n < 6:
        return {}
    yrs = n / 12
    cagr = navs[-1] ** (1 / yrs) - 1 if navs[-1] > 0 else -1
    mu = sum(rets) / n
    sd = (sum((r - mu) ** 2 for r in rets) / (n - 1)) ** 0.5
    peak, mdd = 1.0, 0.0
    for v in navs:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    out = {"cagr": round(cagr * 100, 2), "vol": round(sd * math.sqrt(12) * 100, 2),
           "sharpe": round((mu - rf_m) / sd * math.sqrt(12), 2) if sd else None, "mdd": round(mdd * 100, 2),
           "total": round((navs[-1] - 1) * 100, 1), "best": round(max(rets) * 100, 1), "worst": round(min(rets) * 100, 1),
           "months": n}
    if bench_rets:
        ex = [a - b for a, b in zip(rets, bench_rets)]
        out["hit"] = round(sum(1 for x in ex if x > 0) / len(ex) * 100, 1)
        exm = sum(ex) / len(ex)
        exs = (sum((x - exm) ** 2 for x in ex) / (len(ex) - 1)) ** 0.5
        out["excess_ann"] = round(exm * 12 * 100, 2)
        out["info_ratio"] = round(exm / exs * math.sqrt(12), 2) if exs else None
    return out


def split_stats(months: list[str], rets: list[float], bench: list[float], rf_m: float, cut: str) -> dict:
    res = {}
    for name, sel in (("설계 기간", [i for i, m in enumerate(months) if m <= cut]),
                      ("검증 기간", [i for i, m in enumerate(months) if m > cut])):
        r = [rets[i] for i in sel]
        b = [bench[i] for i in sel]
        nav, v = [], 1.0
        for x in r:
            v *= 1 + x
            nav.append(v)
        res[name] = {"from": months[sel[0]] if sel else None, "to": months[sel[-1]] if sel else None,
                     **stats(nav, r, rf_m, b)}
    return res


# ------------------------------------------------------------------ 200일선 아래 가치주를 사면 어땠나
STUDY = [("cheap_up", "싸고 튼튼 · 200일선 위"), ("cheap_down", "싸고 튼튼 · 200일선 아래"), ("cheap_turn", "싸고 튼튼 · 아래지만 60일선 회복"),
         ("rest_up", "나머지 · 200일선 위"), ("rest_down", "나머지 · 200일선 아래")]


def value_study(months: list, sel: dict, fwd, min_value=70, min_quality=50, horizons=(1, 3, 6, 12)) -> dict:
    """8종목 백테스트는 운이 크다 → 후보 전 종목을 묶음별로 나눠 '그 달 산 뒤 h개월 수익률 − 후보 평균'을 잰다.
    months: 달마다 후보 목록(없으면 None), fwd(i, code, h) → 수익률 또는 None."""
    acc = {k: {h: [] for h in horizons} for k, _ in STUDY}
    n_of = {k: 0 for k, _ in STUDY}
    allm = {h: [] for h in horizons}
    for i, pool in enumerate(months):
        if not pool:
            continue
        pool = [dict(x) for x in pool]
        strategy.pick_scores(pool, sel)
        g = {k: [] for k, _ in STUDY}
        for s in pool:
            cheap = s["pick"]["value"] >= min_value and s["pick"]["quality"] >= min_quality
            g[("cheap_" if cheap else "rest_") + ("down" if s["trend_break"] else "up")].append(s["code"])
            if cheap and s["trend_break"] and s.get("turned"):
                g["cheap_turn"].append(s["code"])
        for k in g:
            n_of[k] += len(g[k])
        for h in horizons:
            r = {s["code"]: fwd(i, s["code"], h) for s in pool}
            r = {c: v for c, v in r.items() if v is not None}
            if len(r) < 20:
                continue
            m = sum(r.values()) / len(r)
            allm[h].append(m)
            for k, L in g.items():
                x = [r[c] for c in L if c in r]
                if x:
                    acc[k][h].append(sum(x) / len(x) - m)
    out = {"min_value": min_value, "min_quality": min_quality, "all": {str(h): round(sum(v) / len(v) * 100, 2) for h, v in allm.items() if v}, "groups": []}
    for k, name in STUDY:
        d = {"id": k, "name": name, "n": n_of[k], "h": {}}
        for h in horizons:
            v = acc[k][h]
            if len(v) < 12:
                continue
            mu = sum(v) / len(v)
            sd = (sum((x - mu) ** 2 for x in v) / (len(v) - 1)) ** 0.5
            d["h"][str(h)] = {"ex": round(mu * 100, 2), "t": round(mu / (sd / (len(v) / h) ** 0.5), 1) if sd else None,   # 겹치는 기간만큼 표본을 줄여 계산
                              "win": round(sum(1 for x in v if x > 0) / len(v) * 100), "months": len(v)}
        out["groups"].append(d)
    return out


# ------------------------------------------------------------------ 실행
def run(cfg_sc: dict, cfg_set: dict, out: Path, fin_budget: int, months_back: int | None = None) -> dict:
    sess = session()
    today = now_kst()
    bt = cfg_sc.get("backtest", {})
    start = date.fromisoformat(bt.get("start", "2016-04-30"))
    mes = month_ends(start, (today - timedelta(days=1)).date())
    if months_back:
        mes = mes[-months_back:]
    mkeys = [m.strftime("%Y-%m") for m in mes]
    krx = KRX(sess)
    mode = "krx" if krx.enabled and krx.check() else "naver"
    log.info("백테스트: %s ~ %s (%d개월) · 모드 %s", mkeys[0], mkeys[-1], len(mkeys), mode)

    listing = universe.fetch_listing(sess)
    try:
        industry = universe.fetch_industries(sess)
    except Exception:  # noqa: BLE001
        industry = {}
    ucfg = cfg_set["universe"]
    names, sectors, shares_now = {}, {}, {}
    P: dict[str, dict[str, float]] = {}   # code → {YYYY-MM: 종가}
    MC: dict[str, dict[str, float]] = {}  # code → {YYYY-MM: 시가총액(원)}
    daily_px: dict[str, dict[str, float]] = {}
    warnings = []

    if mode == "krx":
        cache = ROOT / ".cache" / "krx"
        cache.mkdir(parents=True, exist_ok=True)
        for m in mes:
            got = None
            for k in range(0, 8):
                d = m - timedelta(days=k)
                if d.weekday() >= 5:
                    continue
                f = cache / f"{d:%Y%m%d}.json"
                if f.exists():
                    got = json.loads(f.read_text(encoding="utf-8"))
                else:
                    try:
                        rows = krx.daily(d.strftime("%Y%m%d"))
                    except Exception as e:  # noqa: BLE001
                        log.warning("KRX %s: %s", d, e)
                        rows = []
                    if rows:
                        f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
                        got = rows
                if got:
                    break
            key = m.strftime("%Y-%m")
            for x in got or []:
                it = {"code": x["code"], "name": x["name"], "end_type": "stock", "trading": True,
                      "mcap_eok": (x["mktcap"] or 0) / 1e8, "trade_value_mil": 10 ** 9}
                if universe.is_excluded(it, {**ucfg, "min_mcap_eok": 0, "min_trade_value_mil": 0}):
                    continue
                P.setdefault(x["code"], {})[key] = x["close"]
                MC.setdefault(x["code"], {})[key] = x["mktcap"]
                names[x["code"]] = x["name"]
        for c in P:
            sectors[c] = industry.get(c, "미분류")
    else:
        warnings.append("KRX_API_KEY 가 없어 '지금 상장된 종목'만으로 계산 — 그 사이 상장폐지된 종목이 빠져 결과가 "
                        "실제보다 좋게 나옵니다(생존편향). 키를 넣으면 다음 실행부터 자동으로 바로잡힙니다.")
        cands = [it for it in listing if not universe.is_excluded(it, {**ucfg, "min_trade_value_mil": 0,
                                                                       "min_mcap_eok": ucfg["min_mcap_eok"] * 0.5})]

        def one(it):
            try:
                return it, market.fetch_daily(session(), it["code"], 2900)
            except Exception:  # noqa: BLE001
                return it, None
        with ThreadPoolExecutor(max_workers=8) as ex:
            for it, dd in ex.map(one, cands):
                if not dd:
                    continue
                c = it["code"]
                names[c], sectors[c] = it["name"], industry.get(c, "미분류")
                P[c] = monthly_from_daily(dd, mes)
                sh = (it["mcap_eok"] or 0) * 1e8 / it["price"] if it.get("price") else None
                shares_now[c] = sh
                MC[c] = {k: v * sh for k, v in P[c].items()} if sh else {}
                daily_px[c] = {r[0]: r[4] for r in dd}
        log.info("일봉: %d종목", len(P))

    # 재무 이력: 후보 종목 중 빈 곳 채우기(예산 안에서)
    fh = FinHistory(sess, ROOT / "data" / "fin", budget=Budget(fin_budget))
    if fh.enabled:
        d = Dart(sess, ROOT / ".cache")
        try:
            d.corp_code("005930")
            big = sorted(P, key=lambda c: -max(MC.get(c, {}).values() or [0]))
            targets = [(c, d.corp_code(c)) for c in big if d.corp_code(c)]
            run_updates(fh, targets, today, workers=3, max_minutes=60)
        except Exception as e:  # noqa: BLE001
            log.warning("재무 이력 갱신 실패: %s", e)
    fin = {c: fh.load(c) for c in P}

    # 지수·매크로
    kospi = market.fetch_daily(sess, "KOSPI", 2900)
    kospi_m = monthly_from_daily(kospi, mes)
    mac_hist = {}
    for k, (sid, _) in macro.SERIES.items():
        if k == "kr10y":
            continue
        try:
            mac_hist[k] = macro.fetch_series(sess, sid, days=(today.date() - start).days + 120)
        except Exception as e:  # noqa: BLE001
            log.warning("FRED %s: %s", sid, e)

    def macro_at(day: str) -> dict:
        res = {}
        for k, rows in mac_hist.items():
            past = [r for r in rows if r[0] <= day]
            if not past:
                continue
            res[k] = {"value": past[-1][1], "chg_1m": macro._change(past, 30)}
        return res

    variants = expand_offsets(bt.get("variants") or [{"id": "ours", "name": "우리 방식(전체 규칙)"}])
    w_sc = bt.get("weights", {"value": 35, "quality": 30, "growth": 15, "price_risk": 20})
    rf_y = bt.get("cash_yield_pct", 2.5) / 100
    rf_m = (1 + rf_y) ** (1 / 12) - 1
    cost = bt.get("cost", {"commission": 0.00015, "slippage": 0.001})
    cut = bt.get("split", "2021-12")

    hf = ROOT / "data" / "holdco.json"      # 지금 지주사인 회사(매일 갱신에서 저장). 과거에도 지주사였다고 본다
    holdcos = set(json.loads(hf.read_text(encoding="utf-8"))) if hf.exists() else set()
    # 월별 후보·점수는 변형끼리 같다 → 한 번만 계산
    daily_ix: dict[str, tuple] = {}
    sel = cfg_sc["strategy"]["selection"]
    months_data = []
    for i, m in enumerate(mes):
        key = mkeys[i]
        if i < 12 or i == len(mes) - 1:
            months_data.append(None)
            continue
        asof = (m + timedelta(days=1)).strftime("%Y%m%d")
        day = m.strftime("%Y-%m-%d")
        cands = []
        for c in P:
            px, mc = P[c].get(key), MC.get(c, {}).get(key)
            if not px or not mc or mc < ucfg["min_mcap_eok"] * 1e8:
                continue
            hist = [P[c].get(mkeys[j]) for j in range(i - 12, i + 1)]
            if any(x is None for x in hist[-4:]):
                continue
            rows = rows_of(fin.get(c), asof)
            if len(rows) < 2:
                cands.append({"code": c, "nofin": True})
                continue
            last = rows[-1]
            ni, eqp = last.get("ni_parent"), last.get("equity_parent")
            f3 = [r["ocf"] - r["capex"] for r in rows[-3:] if r.get("ocf") is not None and r.get("capex") is not None]
            h = [x for x in hist if x]
            lo, hi = min(h), max(h)
            rets_m = [hist[j] / hist[j - 1] - 1 for j in range(1, len(hist)) if hist[j] and hist[j - 1]]
            sd = (sum((r - sum(rets_m) / len(rets_m)) ** 2 for r in rets_m) / max(1, len(rets_m) - 1)) ** 0.5 if len(rets_m) > 3 else None
            ma10 = sum(h[-10:]) / len(h[-10:])
            if daily_px.get(c):      # 60일 평균 위로 돌아섰나(네이버 일봉). 월말 자료뿐이면 최근 3개월 평균
                ds, vs = daily_ix.setdefault(c, (list(daily_px[c]), list(daily_px[c].values())))
                j = bisect.bisect_right(ds, day)
                d60 = vs[max(0, j - 60):j]
            else:
                d60 = h[-3:]
            g = None
            if len(rows) >= 4 and (rows[-4].get("ni_parent") or 0) > 0 and (ni or 0) > 0:
                g = (ni / rows[-4]["ni_parent"]) ** (1 / 3) - 1
            r3 = px / hist[-4] - 1 if hist[-4] else None
            cands.append({
                "code": c, "name": names.get(c, c), "sector": sectors.get(c, "미분류"), "group": group_of(names.get(c)),
                "mcap_eok": mc / 1e8, "price": px, "ep": ni / mc if ni is not None else None,
                "bp": eqp / mc if eqp else None, "fcfy": (sum(f3) / len(f3)) / mc if f3 else None, "growth": g,
                "range_pos": (px - lo) / (hi - lo) if hi > lo else 0.5, "vol": sd * math.sqrt(12) * 100 if sd else None,
                "trend_break": px < ma10, "gap200": (px / ma10 - 1) * 100,     # 10개월 평균 ≈ 200일 평균
                "small": mc < sel["min_mcap_eok"] * 1e8,
                "turned": bool(d60) and px > sum(d60) / len(d60),
                "knife": bool(r3 is not None and r3 <= -0.3 and px < ma10),
                "masters": masters.check(rows, mc, px), "fscore": masters.fscore(rows), "_fin_rows": rows,
                "mom": hist[-2] / hist[0] - 1 if hist[0] and hist[-2] else None,
                "ret_3m": r3 * 100 if r3 is not None else None,
                "is_financial": sectors.get(c) in FIN_SECT, "is_holdco": c in holdcos or ((names.get(c) or "").endswith(("홀딩스", "지주")) and sectors.get(c) not in FIN_SECT),
            })
        have = [x for x in cands if not x.get("nofin")]
        score_month(have, w_sc)
        have.sort(key=lambda x: -x["total"])
        for j, x in enumerate(have):
            x["score"] = {"total": x["total"], "grade": "green" if j < 20 else "yellow" if j < 60 else "white",
                          "quality_fails": []}
            x["vol_annual"] = x["vol"]
            x["mos_pct"] = None
        # 위험 모형용 시계열: 네이버면 일봉 1년, KRX 면 월말 24개월
        for x in have:
            def closes(c=x["code"], day=day, i=i):
                if daily_px.get(c):
                    return dict([(d, v) for d, v in daily_px[c].items() if d <= day][-260:])
                return {mkeys[j]: P[c][mkeys[j]] for j in range(max(0, i - 24), i + 1) if P[c].get(mkeys[j])}
            x["_closes_fn"] = closes
        kd = [r for r in kospi if r[0] <= day]
        idx = market.index_trend(kd, cfg_sc["cash"]["ma_short"], cfg_sc["cash"]["ma_long"]) if len(kd) > 130 else None
        months_data.append({"key": key, "have": have, "n_all": len(cands), "n_fin": len(have), "idx": idx,
                            "macro": macro.macro_adjust(macro_at(day), cfg_sc["cash"]["macro"])})
        if i % 12 == 0:
            log.info("  %s: 후보 %d (재무 있음 %d)", key, len(cands), len(have))

    def fwd(i, c, h):
        a, b = P[c].get(mkeys[i]), P[c].get(mkeys[i + h]) if i + h < len(mkeys) else None
        return b / a - 1 if a and b else None
    study = value_study([[x for x in md["have"] if not x["small"]] if md else None for md in months_data], sel, fwd)
    for g in study["groups"]:
        log.info("  묶음 %s n=%d %s", g["name"], g["n"], {h: (x["ex"], x["t"], x["win"]) for h, x in g["h"].items()})
    results = {}
    for v in variants:
        cfg_v = copy.deepcopy(cfg_sc)
        for path, val in (v.get("set") or {}).items():
            node = cfg_v
            ks = path.split(".")
            for kk in ks[:-1]:
                node = node[kk]
            node[ks[-1]] = val
        if mode == "naver":
            cfg_v["strategy"]["risk_model"].update(periods_per_year=252)
        else:
            cfg_v["strategy"]["risk_model"].update(lookback_days=24, min_days=12, periods_per_year=12)
        nav, navs, rets, bench, months, eqw, nhold, turns, delist = 1.0, [], [], [], [], [], [], [], 0
        w_prev: dict[str, float] = {}
        prev: set = set()
        prev_value: set = set()
        last_hold, holds_y, every, since = [], {}, v.get("rebalance_months", 1), 0
        for i in range(len(mes) - 1):
            md = months_data[i]
            if not md:
                continue
            key, nxt = mkeys[i], mkeys[i + 1]
            have = [dict(x) for x in md["have"]]
            if v.get("no_cash"):
                cash_pct = 0
            else:
                cash_pct = strategy.cash_policy(md["idx"], 20, cfg_v, md["macro"])["cash_pct"]
            port = strategy.portfolio_weights(have, cash_pct, cfg_v, prev=prev if cfg_v["strategy"].get("hold_bonus") else set(),
                                              prev_value=prev_value & set(w_prev))
            w_new = {x["code"]: x["weight_pct"] / 100 for x in have if x["weight_pct"] > 0}
            etf_w = port["index_etf_pct"] / 100
            if (since - v.get("offset", 0)) % every and w_prev:      # 이번 달은 안 바꾸는 변형: 오르내린 비중 그대로
                w_new, etf_w = {c: x for c, x in w_prev.items() if P[c].get(key)}, 0.0
            else:
                prev_value = set(port["value"])
            since += 1
            holds_y[key[:4]] = [names.get(c, c) for c, _ in sorted(w_new.items(), key=lambda kv: -kv[1])[:4]]
            cash_w = max(0.0, 1 - sum(w_new.values()) - etf_w)
            # 비용: 종목 매수·매도분
            buys = sum(max(0, w_new.get(c, 0) - w_prev.get(c, 0)) for c in set(w_new) | set(w_prev))
            sells = sum(max(0, w_prev.get(c, 0) - w_new.get(c, 0)) for c in set(w_new) | set(w_prev))
            y = int(key[:4])
            tc = buys * (cost["commission"] + cost["slippage"]) + sells * (cost["commission"] + cost["slippage"] + tax_rate(y))
            r = 0.0
            drift = {}
            for c, wc in w_new.items():
                p0, p1 = P[c].get(key), P[c].get(nxt)
                if p1 is None:
                    delist += 1
                    rr = -1.0 if v.get("delist_minus100") else 0.0
                else:
                    rr = p1 / p0 - 1
                r += wc * rr
                drift[c] = wc * (1 + rr)
            if not (kospi_m.get(nxt) and kospi_m.get(key)):
                continue
            kr = kospi_m[nxt] / kospi_m[key] - 1
            r += etf_w * (kr - 0.0005 / 12) + cash_w * rf_m - tc
            tot_after = 1 + r + tc
            w_prev = {c: x / tot_after for c, x in drift.items()} if tot_after > 0 else {}
            nav *= 1 + r
            navs.append(nav)
            rets.append(r)
            bench.append(kr)
            months.append(nxt)
            eqw.append(round((sum(w_new.values()) + etf_w) * 100, 1))
            nhold.append(len(w_new))
            turns.append((buys + sells) / 2)
            prev = set(w_new)
            last_hold = [{"code": c, "name": names.get(c, c), "w": round(wc * 100, 1)} for c, wc in
                         sorted(w_new.items(), key=lambda kv: -kv[1])]
        bnav, bv = [], 1.0
        for x in bench:
            bv *= 1 + x
            bnav.append(bv)
        results[v["id"]] = {
            "name": v["name"], "desc": v.get("desc", ""), "months": months, "nav": [round(x, 4) for x in navs],
            "equity_pct": eqw, "n_hold": nhold, "stats": stats(navs, rets, rf_m, bench),
            "split": split_stats(months, rets, bench, rf_m, cut), "turnover_ann": round(sum(turns) / max(1, len(turns)) * 12 * 100, 0),
            "avg_hold": round(sum(nhold) / max(1, len(nhold)), 1), "delist_events": delist, "last": last_hold,
            "holds": holds_y if v["id"] in ("ours", "now") else None,
            "_bench": bench,
        }
        log.info("  %s: CAGR %s%% MDD %s%%", v["name"], results[v["id"]]["stats"].get("cagr"), results[v["id"]]["stats"].get("mdd"))
    results = collapse_offsets(results)
    # 벤치마크(코스피 지수)
    first = next(iter(results.values()))
    brets = first["_bench"]
    bnav, bv = [], 1.0
    for x in brets:
        bv *= 1 + x
        bnav.append(round(bv, 4))
    for r in results.values():
        r.pop("_bench", None)
    cov = [md for md in months_data if md]
    coverage = round(sum(md["n_fin"] for md in cov) / max(1, sum(md["n_all"] for md in cov)) * 100, 1)
    if coverage < 80:
        warnings.append(f"재무 이력이 있는 후보가 {coverage}% 뿐 — DART 수집이 끝나면(매일 조금씩) 결과가 바뀝니다.")
    res = {
        "generated_at": today.strftime("%Y-%m-%d %H:%M KST"), "version": sel.get("version"), "mode": mode, "coverage_pct": coverage,
        "warnings": warnings, "variants": results, "study": study,
        "benchmark": {"name": "코스피(가격지수)", "months": first["months"], "nav": bnav, "stats": stats(bnav, brets, rf_m),
                      "split": split_stats(first["months"], brets, brets, rf_m, cut)},
        "assumptions": {
            "rebalance": "매월 말", "costs": f"수수료 {cost['commission'] * 100:.3f}% · 슬리피지 {cost['slippage'] * 100:.1f}% (매수·매도 각각) "
                                            "+ 매도 시 거래세(연도별 0.15~0.25%)",
            "cash_yield": f"현금 연 {rf_y * 100:.1f}%", "etf": "지수 ETF 몫 = 코스피 수익률 − 보수 연 0.05%",
            "fundamentals": "그날까지 접수된 DART 사업보고서만 사용(정정 후 숫자일 수 있음)",
            "score": "시총 1조 원 이상 회사끼리 줄을 세운 순위: 퀄리티(대가 기준·F-스코어·ROE) + 가치(이익·자산·FCF 수익률) + 순이익 3년 성장 + 추세(12개월, 최근 1개월 제외) + 저변동성. "
                     "과거 시점 기록이 없는 목표가·예상EPS·수주는 빠짐",
            "split": f"설계 기간 ~{cut}, 검증 기간 그 이후", "dividends": "제외(가격 수익률)",
            "universe": f"그 달 시총 {ucfg['min_mcap_eok']:,}억↑" + (" · 그 달 상장 전 종목(KRX)" if mode == "krx" else " · 지금 상장 종목만(네이버)"),
        },
    }
    out.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log.info("backtest.json 저장 (재무 커버리지 %s%%)", coverage)
    return res


def main(argv=None) -> int:
    import logging
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "backtest.json"))
    ap.add_argument("--fin-budget", type=int, default=12000)
    ap.add_argument("--months", type=int, default=0)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg_sc = yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))
    cfg_set = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"))
    run(cfg_sc, cfg_set, Path(a.out), a.fin_budget, a.months or None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
