"""데이터 갱신 진입점:  python -m collector.main

1) 모임 시트 읽기(settings.yaml 의 sheet.enabled 가 true 일 때만. 켰는데 못 읽으면 중단)
2) 코스피·코스닥 전체 목록 + 업종 분류
3) 필터 통과 종목(시트를 켰으면 모임 발표 종목도) 상세 수집(병렬)  4) 업종 벤치마크·목표가·점수
5) 상위 N종목 DART(희석·부채·대주주) 반영 후 재채점  6) 투자아이디어·Risk·목표가 근거 자동 작성
7) site/data/latest.json, site/data/stock/{code}.json, history 스냅샷 저장
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from . import consensus, macro, market, scoring, strategy, thesis, universe
from .dart import Dart
from .groups import group_of, is_holdco, link_groups
from . import aipicks, backtest_lev, follow, gurus, hot, masters, myport, sec_us, us, webcache, yahoo_us
from .fin_history import Budget, FinHistory, rows_of, run_updates
from .sheet import club_target, fetch_csv, parse_sheet
from .util import first, log, median, now_kst, pct, session

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "site" / "data"
CACHE = ROOT / ".cache"
FINANCIAL_SECTORS = {"은행", "증권", "생명보험", "손해보험", "카드", "기타금융", "창업투자"}

_tls = threading.local()


def tsess():
    if not hasattr(_tls, "s"):
        _tls.s = session()
    return _tls.s


def load_yaml(p: Path) -> dict:
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def clean(o):
    if isinstance(o, float):
        if math.isnan(o) or math.isinf(o):
            return None
        return round(o, 4)
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items() if not str(k).startswith("_") or k == "_src"}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


# ------------------------------------------------------------------ 히스토리(컨센서스 변화 추적)
def load_history(hist_dir: Path) -> list[dict]:
    out = []
    for p in sorted(hist_dir.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return out


def find_snapshot(history: list[dict], today: datetime, lookback: int) -> dict | None:
    best, best_gap = None, None
    for h in history:
        try:
            d = datetime.strptime(h["date"], "%Y-%m-%d")
        except Exception:  # noqa: BLE001
            continue
        age = (today.replace(tzinfo=None) - d).days
        if age < lookback / 2:
            continue
        gap = abs(age - lookback)
        if best_gap is None or gap < best_gap:
            best, best_gap = {**h, "_age": age}, gap
    return best


def revision(code: str, annual: dict, year: int, snap: dict | None) -> tuple[float | None, str | None]:
    if not snap:
        return None, None
    old = (snap.get("items") or {}).get(code, {}).get("eps") or {}
    for y in (year + 1, year):
        now_v = (annual.get(str(y)) or {}).get("eps")
        old_v = old.get(str(y))
        if now_v is not None and old_v not in (None, 0) and old_v > 0:
            return (now_v / old_v - 1) * 100, f"{y}년 EPS 추정치, {snap['_age']}일 전 대비"
    return None, None


def surprise(code: str, quarters: dict, history: list[dict]) -> tuple[float | None, str | None]:
    """최근 확정 분기 영업이익 ÷ (발표 전 마지막으로 저장된 그 분기 컨센서스) − 1."""
    act = sorted(k for k, v in quarters.items() if not v.get("estimate"))
    if not act:
        return None, None
    k = act[-1]
    actual = quarters[k].get("op_income")
    est = None
    for h in sorted(history, key=lambda x: x.get("date", "")):
        v = ((h.get("items") or {}).get(code) or {}).get("q", {}).get(k)
        if v is not None:
            est = v  # 가장 최근(=발표 직전) 스냅샷 값이 남는다
    if actual is None or not est or est <= 0:
        return None, None
    return (actual / est - 1) * 100, k


# ------------------------------------------------------------------ 종목 1개 수집
def collect_one(base: dict, st, today: datetime, cfg_set: dict) -> dict:
    """base: 전체 목록의 한 줄(현재가·시총 포함). st: 모임 시트 종목(없으면 None)."""
    code = base["code"]
    sess = tsess()
    errors: list[str] = []
    rec: dict = {"code": code, "name": base.get("name") or (st.name if st else code), "market": base.get("market"),
                 "sources": {}, "club": st is not None}

    nv = {}
    try:
        nv = market.fetch_naver_summary(sess, code, with_basic=base.get("price") is None)
    except Exception as e:  # noqa: BLE001
        errors.append(f"네이버 지표: {e}")

    daily = None
    try:
        daily = market.fetch_daily(sess, code, cfg_set["collect"]["daily_count"])
        rec["sources"]["chart"] = "네이버 일봉"
    except Exception as e:  # noqa: BLE001
        errors.append(f"네이버 일봉: {e}")
    deriv = market.derive_from_daily(daily) if daily else {}

    annual, summary = {}, []
    try:
        annual, summary = consensus.fetch_finance(sess, code)
    except Exception as e:  # noqa: BLE001
        errors.append(f"네이버 재무·컨센서스: {e}")
    quarters = {}
    try:
        quarters = consensus.fetch_quarter(sess, code)
    except Exception as e:  # noqa: BLE001
        errors.append(f"네이버 분기 실적: {e}")

    price = first(base.get("price"), nv.get("price"), deriv.get("last_close"), st.sheet_price if st else None)
    if base.get("price") or nv.get("price"):
        rec["sources"]["price"] = "네이버"
    elif deriv.get("last_close"):
        rec["sources"]["price"] = "일봉 종가"
    elif price:
        rec["sources"]["price"] = "시트"
    rec.update(price=price, change_pct=first(base.get("change_pct"), nv.get("change_pct")),
               price_time=first(base.get("price_time"), nv.get("price_time"), deriv.get("last_date")))
    rec["is_etf"] = base.get("end_type") == "etf" or (nv.get("stock_type") or "").lower() == "etf"
    rec["summary"] = summary

    est = consensus.estimates_for(annual, consensus.base_year(annual, today.year))
    fy = est["year"]
    rec["annual"] = {y: annual[y] for y in sorted(annual)[-5:]}
    rec["est"] = est
    rec["quarters"] = quarters
    qs = consensus.quarter_signals(quarters)
    rec.update(last_q=qs.get("last_q"), next_q=qs.get("next_q"), next_op_est=qs.get("next_op_est"),
               q_op_yoy=qs.get("op_yoy"), q_op_qoq=qs.get("op_qoq"), q_turnaround=qs.get("op_turnaround"))
    actual_years = sorted(y for y, v in annual.items() if not v.get("estimate"))
    rec["op_income_last"] = annual[actual_years[-1]].get("op_income") if actual_years else None
    rec["op_growth"] = first(est.get("op_income_g_next"), est.get("op_income_g_cur"))

    eps_cur, eps_next = est["cur"].get("eps"), est["next"].get("eps")
    fwd_eps, fwd_basis, short = None, None, None
    if eps_cur is not None and eps_next is not None:
        w = max(0.0, min(1.0, ((fy - today.year) * 12 + 12 - today.month) / 12))      # 그 회계연도가 끝날 때까지 남은 몫
        fwd_eps, fwd_basis, short = w * eps_cur + (1 - w) * eps_next, "12개월 선행", "12M 선행"
    elif eps_next is not None:
        fwd_eps, fwd_basis, short = eps_next, f"{fy + 1}E", f"{fy + 1}E"
    elif eps_cur is not None and est["cur"].get("estimate"):
        fwd_eps, fwd_basis, short = eps_cur, f"{fy}E", f"{fy}E"
    fwd_per = price / fwd_eps if (price and fwd_eps) else None
    if fwd_per is None and nv.get("fwd_per_naver") is not None:
        fwd_per, fwd_basis = nv["fwd_per_naver"], "네이버 추정PER"
    rec.update(per=first(nv.get("per"), st.sheet_per if st else None), pbr=nv.get("pbr"),
               fwd_eps=fwd_eps, fwd_per=fwd_per, fwd_basis=fwd_basis, fwd_basis_short=short,
               roe=first(est["prev"].get("roe"), est["cur"].get("roe")),
               div_yield=nv.get("div_yield"),
               mcap_eok=first(base.get("mcap_eok"), nv.get("mcap_eok"), st.sheet_mcap if st else None),
               debt_ratio=first(est["prev"].get("debt_ratio"), est["cur"].get("debt_ratio")))
    rec["debt_basis"] = "네이버 연간 재무" if rec["debt_ratio"] is not None else None

    hi = first(nv.get("high52"), deriv.get("high52_calc"))
    lo = first(nv.get("low52"), deriv.get("low52_calc"))
    rec.update(high52=hi, low52=lo)
    rec["range_pos"] = ((price - lo) / (hi - lo)) if (price and hi and lo and hi > lo) else None
    for k in ("ret_1w", "ret_1m", "ret_3m", "ret_6m", "ret_12m", "vol_annual", "low_60d", "low_120d", "ma200", "below_ma200"):
        rec[k] = deriv.get(k)

    rec["target_cons"] = nv.get("cons_target")
    rec["cons_date"] = nv.get("cons_date")
    rec["cons_opinion"] = nv.get("cons_opinion")

    if st:  # 모임 발표 종목
        ct, _ = club_target(st)
        rec["target_club"] = ct
        rec["club_sector"] = st.sector
        pitches = []
        for p in st.pitches:
            base_px = p.price_at_pitch or (market.price_on_or_after(daily, p.date) if daily else None)
            pitches.append({"presenter": p.presenter, "date": p.date, "price_at_pitch": base_px,
                            "target": p.target, "target_raw": p.target_raw, "return_since": pct(price, base_px)})
        rec["pitches"] = pitches
        rec["sheet"] = {"idea": st.idea, "risk": st.risk, "basis": st.basis, "note": st.note, "qna": st.qna, "etc": st.etc}
    else:
        rec["target_club"] = None
    rec["errors"] = errors
    rec["_daily"] = daily
    rec["_deriv"] = deriv
    return rec


# ------------------------------------------------------------------ 업종 벤치마크
def sector_stats(recs: list[dict]) -> dict:
    groups: dict[str, list] = {}
    for r in recs:
        groups.setdefault(r["sector"], []).append(r)
    out = {}
    for sec, rs in groups.items():
        pers = [r["per"] for r in rs if r.get("per") and 0 < r["per"] < 200]
        pbrs = [r["pbr"] for r in rs if r.get("pbr") and 0 < r["pbr"] < 30]
        out[sec] = {"n": len(rs), "per_median": median(pers), "n_per": len(pers),
                    "pbr_median": median(pbrs), "n_pbr": len(pbrs),
                    "per_mean": (sum(pers) / len(pers)) if pers else None,
                    "pbr_mean": (sum(pbrs) / len(pbrs)) if pbrs else None,
                    "codes": [r["code"] for r in rs]}
    return out


def score_input(r: dict) -> dict:
    est = r["est"]
    return {
        "price": r["price"], "target": r["target"], "target_source": r["target_source"],
        "per": r["per"], "pbr": r["pbr"], "fwd_per": r["fwd_per"],
        "bench_per": r["bench"]["per"], "bench_pbr": r["bench"]["pbr"],
        "eps_growth": first(est.get("eps_g_next"), est.get("eps_g_cur")),
        "eps_growth_label": r["eps_growth_label"],
        "op_growth": r.get("op_growth"), "turnaround": r["turnaround"],
        "mos_pct": r.get("mos_pct"), "roe": r.get("roe"), "has_consensus": bool(r.get("target_cons")), "op_income_last": r.get("op_income_last"),
        "surprise_pct": r.get("surprise_pct"), "q_op_yoy": r.get("q_op_yoy"), "q_turnaround": r.get("q_turnaround"),
        "orders_pct": (r.get("orders") or {}).get("sum_pct_of_sales"), "orders_count": (r.get("orders") or {}).get("count"),
        "revision_pct": r.get("revision_pct"), "range_pos": r["range_pos"],
        "ret_1m": r["ret_1m"], "ret_3m": r["ret_3m"], "vol_annual": r.get("vol_annual"),
        "below_ma200": r.get("below_ma200"), "is_holdco": r.get("is_holdco"),
        "dilution_pct": r.get("dilution_pct"),
        "masters_ratio": (r.get("masters") or {}).get("ratio"), "masters_met": (r.get("masters") or {}).get("met"),
        "masters_known": (r.get("masters") or {}).get("known"),
        "fscore": (r.get("fscore") or {}).get("score"), "fscore_known": (r.get("fscore") or {}).get("known"),
        "debt_ratio": None if r["is_financial"] else r["debt_ratio"],
        "memo_text": ((r.get("sheet") or {}).get("risk") or "") + "\n" + ((r.get("sheet") or {}).get("note") or ""),
    }


def load_my_portfolio(out_dir: Path) -> dict:
    p = out_dir / "my_portfolio.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except ValueError:
        log.warning("my_portfolio.json 형식 오류 — 무시")
        return {}


def prev_us_pct(out_dir: Path) -> float:
    try:
        d = json.loads((out_dir / "portfolio.json").read_text(encoding="utf-8"))
        return round(sum(a["pct"] for a in d["allocation"] if a["key"] in ("us_stocks", "us_etf")), 1)
    except Exception:  # noqa: BLE001
        return 0.0


def load_prev_portfolio(out_dir: Path, bucket: str | None = None, version: str | None = None) -> set:
    """어제 담고 있던 종목코드(bucket 을 주면 그 자리의 종목만). 고르는 규칙이 바뀐 날(version 이 다름)은 보유 가산 없이 새로 고른다"""
    p = out_dir / "portfolio.json"
    try:
        pf = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        if (pf.get("rules") or {}).get("version") != version:
            return set()
        return {s["code"] for s in pf.get("stocks", []) if bucket in (None, s.get("bucket"))}
    except (ValueError, KeyError):
        return set()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="테스트용: 유니버스 앞 N종목만(+모임 종목)")
    ap.add_argument("--out", default=str(DATA))
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    cfg_set = load_yaml(ROOT / "config" / "settings.yaml")
    cfg_sc = load_yaml(ROOT / "config" / "scoring.yaml")
    cfg_rs = load_yaml(ROOT / "config" / "research.yaml")
    ucfg = cfg_set["universe"]
    out_dir = Path(args.out)
    sess = session()
    today = webcache.start(now_kst())
    if webcache.reusing():
        log.info("받아 둔 자료로 다시 계산: %s 기준", today.strftime("%Y-%m-%d %H:%M"))

    # 1) 모임 시트(켰을 때만) ------------------------------------------------
    club, sheet_stats = {}, None
    if cfg_set["sheet"].get("enabled"):
        try:
            club_stocks, sheet_stats = parse_sheet(fetch_csv(sess, cfg_set["sheet"]["id"], cfg_set["sheet"]["gid"]))
        except Exception as e:  # noqa: BLE001
            log.error("시트 읽기 실패 → 갱신 중단(기존 데이터 유지): %s", e)
            return 2
        club = {s.code: s for s in club_stocks}

    # 2) 전체 목록 + 업종 ---------------------------------------------------
    try:
        listing = universe.fetch_listing(sess)
    except Exception as e:  # noqa: BLE001
        log.error("전체 종목 목록 수집 실패 → 중단: %s", e)
        return 3
    if len(listing) < ucfg.get("min_listing", 1000):
        log.error("전체 목록이 %d건뿐 → 비정상으로 보고 중단", len(listing))
        return 3
    try:
        industry = universe.fetch_industries(sess)
    except Exception as e:  # noqa: BLE001
        log.warning("업종 분류 실패: %s", e)
        industry = {}

    by_code = {it["code"]: it for it in listing}
    excluded: dict[str, int] = {}
    cands = []
    for it in listing:
        why = universe.is_excluded(it, ucfg)
        if why and it["code"] not in club:
            excluded[why] = excluded.get(why, 0) + 1
            continue
        cands.append(it)
    for code, st in club.items():  # 목록에 없는 모임 종목(코드 변경 등)
        if code not in by_code:
            cands.append({"code": code, "name": st.name, "market": st.market_hint, "price": None})
    if args.limit:
        cands = cands[: args.limit] + [c for c in cands[args.limit:] if c["code"] in club]
    log.info("유니버스: 전체 %d → 분석 대상 %d (제외 %s)", len(listing), len(cands), excluded)

    # 3) 상세 수집(병렬) ----------------------------------------------------
    recs = []
    with ThreadPoolExecutor(max_workers=ucfg.get("workers", 8)) as ex:
        futs = [ex.submit(collect_one, c, club.get(c["code"]), today, cfg_set) for c in cands]
        for i, f in enumerate(futs, 1):
            try:
                recs.append(f.result())
            except Exception as e:  # noqa: BLE001
                log.warning("수집 실패 %s: %s", cands[i - 1]["code"], e)
            if i % 200 == 0:
                log.info("상세 수집 %d/%d", i, len(cands))
    have = sum(1 for r in recs if r["price"] and r.get("_daily"))
    if not recs or have / len(recs) < cfg_set["collect"]["min_price_coverage"]:
        log.error("시세 수집률 %.0f%% → 비정상으로 보고 중단", (have / max(1, len(recs))) * 100)
        return 3

    for r in recs:
        r["sector"] = industry.get(r["code"]) or (club[r["code"]].sector if r["code"] in club else None) or "미분류"
        r["is_financial"] = r["sector"] in FINANCIAL_SECTORS
        r["is_holdco"] = is_holdco(r)
        r["group"] = group_of(r["name"])

    # 4) 벤치마크·목표가·점수 ----------------------------------------------
    min_n = cfg_sc["valuation"]["sector_min_members"]
    secstats = sector_stats(recs)
    all_per = median([r["per"] for r in recs if r.get("per") and 0 < r["per"] < 200])
    all_pbr = median([r["pbr"] for r in recs if r.get("pbr") and 0 < r["pbr"] < 30])
    hist_dir = out_dir / "history"
    history = load_history(hist_dir)
    snap = find_snapshot(history, today, cfg_sc["alpha"]["revision_lookback_days"])

    def score_all(rs):
        for r in rs:
            r["score"] = scoring.score_stock(score_input(r), cfg_sc)

    # 지주사는 자회사 업종 PER을 그대로 쓰면 내재가치가 부풀려진다(이익 이중 반영·지주 할인 무시) → 지주사끼리 비교
    hold = [r for r in recs if r["is_holdco"]]
    h_per = median([r["per"] for r in hold if r.get("per") and 0 < r["per"] < 200])
    h_pbr = median([r["pbr"] for r in hold if r.get("pbr") and 0 < r["pbr"] < 30])
    log.info("지주사 %d종목 · PER 중앙 %s · PBR 중앙 %s", len(hold), h_per, h_pbr)
    nav_codes = {x["code"] for n in (cfg_sc["target"].get("nav") or {}).values() for x in n["stakes"]}
    for r in recs:
        ss = secstats[r["sector"]]
        if r["is_holdco"] and len(hold) >= min_n and h_per and h_pbr:
            r["bench"] = {"per": h_per, "per_src": f"지주사 중앙값({len(hold)}종목)", "pbr": h_pbr,
                          "pbr_src": f"지주사 중앙값({len(hold)}종목)", "holdco": True}
        elif ss["n_per"] >= min_n:
            bper, bper_src = ss["per_median"], f"{r['sector']} 업종 중앙값({ss['n_per']}종목)"
        else:
            bper, bper_src = all_per, "전체 종목 중앙값"
        if not r.get("bench"):
            if ss["n_pbr"] >= min_n:
                bpbr, bpbr_src = ss["pbr_median"], f"{r['sector']} 업종 중앙값({ss['n_pbr']}종목)"
            else:
                bpbr, bpbr_src = all_pbr, "전체 종목 중앙값"
            r["bench"] = {"per": bper, "per_src": bper_src, "pbr": bpbr, "pbr_src": bpbr_src}
        r["intrinsic"], r["intrinsic_basis"] = thesis.intrinsic_value(r, cfg_sc)
        r["mos_pct"] = (r["intrinsic"] / r["price"] - 1) * 100 if (r["intrinsic"] and r["price"]) else None
        r["intrinsic_outlier"] = False
        if r["mos_pct"] is not None and r["mos_pct"] > cfg_sc["target"].get("intrinsic_outlier_pct", 300):
            # 내재가치가 현재가의 4배 초과 → 이익 급변·일회성 가능성: 보수적으로 내재가치를 쓰지 않는다
            r["intrinsic_outlier"], r["intrinsic"], r["mos_pct"] = True, None, None
        r["target"], r["target_source"] = thesis.conservative_target(r, cfg_sc)
        nav = thesis.nav_target(r, {c: (by_code.get(c) or {}).get("price") for c in nav_codes}, cfg_sc)
        if nav:        # 내재가치 자리에도 할인을 뺀 값을 둔다 → 안전마진이 부풀지 않는다
            r["target"], r["intrinsic_basis"], r["nav_each"] = nav
            r["target_source"], r["intrinsic"], r["intrinsic_outlier"] = "자산가치", r["target"], False
            r["mos_pct"] = (r["target"] / r["price"] - 1) * 100
        r["surprise_pct"], r["surprise_q"] = surprise(r["code"], r["quarters"], history)
        r["orders"] = None
        est = r["est"]
        r["eps_growth_label"] = f"{est['year'] + (est.get('eps_g_next') is not None)}E EPS"
        r["turnaround"] = bool(est.get("turnaround_next") or (est.get("eps_g_next") is None and est.get("turnaround_cur")))
        r["revision_pct"], r["revision_basis"] = revision(r["code"], r["annual"], est["year"], snap)
        r["dilution_pct"] = None
    score_all(recs)

    # 5) DART: 상위 N + 모임 종목 -------------------------------------------
    dart = Dart(sess, CACHE)
    for r in recs:
        r["dart"] = {"enabled": dart.enabled}
    if dart.enabled:
        top_n = cfg_sc["risk"].get("dart_top_n", 60)
        ranked = sorted(recs, key=lambda r: -(r["score"]["total"] or 0))
        targets = {r["code"] for r in ranked[:top_n]} | set(club)
        min_mc = (cfg_sc["strategy"].get("selection") or {}).get("min_mcap_eok", 0)
        targets |= {r["code"] for r in [r for r in ranked if (r.get("mcap_eok") or 0) >= min_mc][:80]}  # 포트폴리오 후보군
        try:
            dart.corp_code("005930")  # 고유번호 파일을 한 번만 받아 둔다
        except Exception as e:  # noqa: BLE001
            log.warning("DART 고유번호 파일 실패: %s", e)
            targets = set()

        def do_dart(r):
            try:
                corp = dart.corp_code(r["code"])
                if not corp:
                    raise RuntimeError("DART 고유번호 없음(ETF·리츠 등)")
                d = Dart(tsess(), CACHE)
                d._corp = dart._corp
                fin = d.financials(corp, today)
                dil = d.dilution(corp, today, cfg_sc["risk"]["cb_lookback_years"], cfg_sc["risk"]["rights_lookback_years"])
                hold = d.major_holder(corp, today)
                try:
                    r["orders"] = d.orders(corp, today, cfg_sc["alpha"]["orders_months"])
                except Exception as e:  # noqa: BLE001
                    r["errors"].append(f"DART 수주 공시: {e}")
                r["dart"].update(corp_code=corp, financials=fin, dilution=dil, holder=hold)
                r["dilution_pct"] = dil.get("potential_pct")
                if fin.get("debt_ratio") is not None:
                    r["debt_ratio"], r["debt_basis"] = fin["debt_ratio"], "DART " + fin.get("debt_ratio_basis", "")
            except Exception as e:  # noqa: BLE001
                r["errors"].append(f"DART: {e}")

        sel = [r for r in recs if r["code"] in targets]
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(do_dart, sel))
        score_all(sel)
        log.info("DART 반영: %d종목", len(sel))

    # 5-2) DART 재무 이력(2015~) → 대가 점검표(그레이엄·버핏·린치) + F-스코어 -------------
    #      (day-trader-skill-kr 의 trader-kr-masters 기준). 호출 예산 안에서 상위 종목부터 채운다.
    qcfg = cfg_sc["strategy"].get("quality_gate", {})
    fh = FinHistory(sess, ROOT / "data" / "fin", budget=Budget(qcfg.get("fin_call_budget", 5000)))
    my_codes = {h.get("code") for h in (load_my_portfolio(out_dir).get("holdings") or [])}
    ver = (cfg_sc["strategy"].get("selection") or {}).get("version")
    prev_codes, prev_value = load_prev_portfolio(out_dir, version=ver), load_prev_portfolio(out_dir, "가치주", ver)
    held_codes = prev_codes if today >= follow.FIRST else set()      # 아직 한 번도 사지 않았으면 보유 가산 없이 점수 순서 그대로
    if fh.enabled and dart.enabled:
        ranked = sorted(recs, key=lambda r: -(r["score"]["total"] or 0))
        first_ = [r for r in ranked if r["code"] in my_codes or r["code"] in prev_codes]
        rest = [r for r in ranked if r not in first_]
        min_mc = (cfg_sc["strategy"].get("selection") or {}).get("min_mcap_eok", 0)
        order = first_ + [r for r in rest if (r.get("mcap_eok") or 0) >= min_mc] + [r for r in rest if (r.get("mcap_eok") or 0) < min_mc]
        targets = []
        for r in order:
            try:
                corp = dart.corp_code(r["code"])
            except Exception:  # noqa: BLE001
                corp = None
            if corp:
                targets.append((r["code"], corp))
        run_updates(fh, targets, today, max_minutes=qcfg.get("fin_max_minutes", 20))
    n_fin = 0
    for r in recs:
        rows = rows_of(fh.load(r["code"]))
        r["_fin_rows"] = rows
        mc = (r.get("mcap_eok") or 0) * 1e8 or None
        r["masters"] = masters.check(rows, mc, r.get("price"))
        r["fscore"] = masters.fscore(rows)
        n_fin += bool(r["masters"])
    log.info("대가 점검표: %d/%d종목 (재무 이력 있음)", n_fin, len(recs))
    score_all(recs)

    # 6) 순위·현금·비중·전략·투자논리 ----------------------------------------
    for r in recs:   # 추세: 최근 1개월을 뺀 12개월 수익률, 200일 평균
        cl = [x[4] for x in (r.get("_daily") or [])][-251:]
        r["gap200"] = (cl[-1] / (sum(cl[-200:]) / 200) - 1) * 100 if len(cl) >= 200 else None
        r["trend_break"] = r["gap200"] is not None and r["gap200"] < 0
        r["mom"] = cl[-21] / cl[0] - 1 if len(cl) >= 150 and cl[0] else None
        r["small"] = (r.get("mcap_eok") or 0) < cfg_sc["strategy"]["selection"]["min_mcap_eok"]
    # 화면 점수·등급·순위 = 포트폴리오 점수. 점수는 하나만 둔다(기본점수와 AI 점수를 섞은 것)
    ai = aipicks.load(out_dir / "research", cfg_sc["strategy"], today)
    aipicks.attach(ai, recs)
    strategy.unify(recs, cfg_sc["strategy"]["selection"])
    recs.sort(key=lambda r: -r["score"]["total"])
    for i, r in enumerate(recs, 1):
        r["rank"] = i

    idx = None
    index_series, index_daily = {}, {}
    for sym in ("KOSPI", "KOSDAQ"):
        try:
            dd = market.fetch_daily(sess, sym, 300)
            index_daily[sym] = dd
            closes = [r[4] for r in dd]
            ma = lambda n, i: (sum(closes[i - n + 1:i + 1]) / n) if i >= n - 1 else None  # noqa: E731
            index_series[sym] = {"rows": [[r[0], r[4], ma(60, i), ma(120, i)] for i, r in enumerate(dd)][-250:],
                                 "change_pct": (closes[-1] / closes[-2] - 1) * 100 if len(closes) > 1 else None}
            if sym == cfg_sc["cash"]["index_symbol"]:
                idx = market.index_trend(dd, cfg_sc["cash"]["ma_short"], cfg_sc["cash"]["ma_long"])
        except Exception as e:  # noqa: BLE001
            log.warning("%s 지수 수집 실패: %s", sym, e)
    mac = macro.fetch_macro(sess)
    mac_adj = macro.macro_adjust(mac, cfg_sc["cash"]["macro"])
    n_green = sum(1 for r in recs if r["score"]["grade"] == "green")
    cash = strategy.cash_policy(idx, n_green, cfg_sc, mac_adj)
    log.info("최대주주로 같은 그룹에 묶은 종목: %d", link_groups(recs))
    if len(hold) >= 30:       # 백테스트가 지주사를 가려내는 데 쓴다. 오늘 분석 대상이 아닌 회사는 전에 적어 둔 대로 둔다
        hf, seen = ROOT / "data" / "holdco.json", {r["code"] for r in recs}
        keep = {c: n for c, n in (json.loads(hf.read_text(encoding="utf-8")) if hf.exists() else {}).items() if c not in seen}
        hf.write_text(json.dumps(dict(sorted({**keep, **{r["code"]: r["name"] for r in hold}}.items())), ensure_ascii=False, indent=0), encoding="utf-8")
    port = strategy.portfolio_weights(recs, cash["cash_pct"], cfg_sc, prev=held_codes, prev_value=prev_value, ai=ai)
    ov = cfg_sc.get("overseas") or {}
    usd = None
    hot_now = None              # 초고수익형: 지금 살 미국 3종목과 순위표
    try:
        hot_now = hot.current(us.fetch_listing(12), ai_out=(ai or {}).get("out"))
    except Exception as e:  # noqa: BLE001
        log.warning("초고수익형 신호 실패: %s", e)
    if ov.get("enabled"):
        eq_total = 100 - cash["cash_pct"]
        try:
            usd = us.collect(cfg_sc, cfg_set.get("workers", 8), extra=[x["code"] for x in (hot_now or {}).get("rows", []) + (ai or {}).get("picks", []) if x.get("market") != "KR"])
            up = us.select(usd["recs"], cash["cash_pct"], cfg_sc, held_codes, prev_value, ai)
            strategy.merge_focus(port, recs, up, usd["recs"], eq_total, cfg_sc, held_codes)
        except Exception as e:  # noqa: BLE001
            log.warning("해외 수집 실패 → 어제 해외 몫만큼 S&P500 ETF: %s", e)
            held = min(prev_us_pct(out_dir), eq_total)
            usd = None
            strategy.scale_portfolio(port, recs, 1 - held / eq_total)
            up = {"log": [], "rules": {}, "core": [], "satellite": [], "index_etf_pct": held, "sectors": [], "error": str(e)[:120]}
        up["sectors"] = [{**d, "market": "US"} for d in up["sectors"] if not d.get("etf")]
        port["us"] = up
        picks = [r for r in recs if r["weight_pct"] > 0] + [r for r in (usd or {}).get("recs", []) if r["weight_pct"] > 0]
        cov, codes_ = strategy.risk_model(picks, cfg_sc["strategy"].get("risk_model", {}))
        port["risk"] = {**strategy.portfolio_risk(picks, cov, codes_), "method": "점수 집중형(상한 없음)"}
        th: dict[str, float] = {}
        for r in picks:
            k = us.broad_sector(r["sector"])
            th[k] = round(th.get(k, 0) + r["weight_pct"], 1)
        if th:
            k = max(th, key=th.get)
            port["concentration"] = {"theme": k, "pct": th[k], "of_equity": round(th[k] / eq_total * 100),
                                     "names": [r["name"] for r in picks if us.broad_sector(r["sector"]) == k],
                                     "top": max(picks, key=lambda r: r["weight_pct"])["name"],
                                     "top_pct": max(r["weight_pct"] for r in picks)}
    cash["effective_cash_pct"] = round(100 - sum(r["weight_pct"] for r in recs), 1)
    cash["portfolio_size"] = len(port["core"]) + len(port["satellite"])
    both = recs + ((usd or {}).get("recs") or [])
    port["ai"] = aipicks.settle(ai, both, port["log"] + (port.get("us") or {}).get("log", []))
    aipicks.mark(ai, both)
    port["allocation"] = strategy.asset_allocation(recs, port, cash["cash_pct"], mac, cfg_sc)
    if port.get("us"):
        al = port["allocation"]
        al[0]["label"], al[1]["label"] = "국내 주식", "코스피200 ETF"
        us_st = round(sum(d["pct"] for d in port["us"]["sectors"]), 1)
        al.insert(2, {"key": "us_stocks", "label": "해외 주식", "pct": us_st, "color": "#8b7cf6", "note": "미국 상장 주식(달러)"})
        al.insert(3, {"key": "us_etf", "label": "S&P500 ETF", "pct": port["us"]["index_etf_pct"], "color": "#b197fc",
                      "note": "해외 자료를 못 받은 날의 대체"})
        if port["us"]["index_etf_pct"] > 0:
            port["us"]["sectors"].append({"sector": "S&P500 ETF", "pct": port["us"]["index_etf_pct"], "stocks": [], "etf": True,
                                          "market": "US"})
        for sym, key in (("SPX", "spx"), ("NASDAQ", "ndq")):
            dd = (usd or {}).get(key) or []
            if len(dd) < 2:
                continue
            c_ = [r[4] for r in dd]
            index_series[sym] = {"rows": [[r[0], r[4], *(sum(c_[i - n + 1:i + 1]) / n if i >= n - 1 else None for n in (60, 120))]
                                          for i, r in enumerate(dd)][-250:],
                                 "change_pct": (c_[-1] / c_[-2] - 1) * 100}
    for r in recs:
        r["_gate"] = strategy.quality_gate(r, qcfg)
        r["gate"] = r["_gate"]

    for r in recs:
        if r["price"] and r.get("_daily"):
            r["plan"] = strategy.entry_plan(r["price"], r["_deriv"], cfg_sc)
            r["plan"].update(strategy.exit_plan(r["price"], r["target"], cfg_sc))
        else:
            r["plan"] = None
        r["thesis"] = thesis.build(r, mac_adj[1])
        r["process"] = thesis.process(r, cfg_sc["strategy"]["selection"])
        r["sensitivity"] = thesis.sensitivity(r, cfg_sc)

    # 6-2) 내 포트폴리오 · 현인들의 포트폴리오 ---------------------------------
    my = load_my_portfolio(out_dir)
    my_res = None
    if my.get("holdings"):
        try:
            by_name = {(it.get("name") or "").replace(" ", ""): it for it in listing}
            hs = myport.resolve(my["holdings"], by_name, by_code)
            recs_by_code = {r["code"]: r for r in recs}
            extra, series = {}, {}
            for h in hs:
                if not h["code"]:
                    continue
                r = recs_by_code.get(h["code"])
                if r and r.get("_daily"):
                    series[h["code"]] = {d[0]: d[4] for d in r["_daily"]}
                    continue
                it = by_code.get(h["code"]) or {}
                try:
                    dd = market.fetch_daily(sess, h["code"], 300)
                    series[h["code"]] = {d[0]: d[4] for d in dd}
                    extra[h["code"]] = {"price": it.get("price") or dd[-1][4], "name": it.get("name"),
                                        "is_etf": it.get("end_type") not in ("stock", ""),
                                        "sector": "ETF" if it.get("end_type") not in ("stock", "") else (industry.get(h["code"]) or "기타")}
                except Exception as e:  # noqa: BLE001
                    log.warning("내 종목 %s 시세 실패: %s", h["code"], e)
            ix = {row[0]: row[1] for row in (index_series.get("KOSPI") or {}).get("rows", [])}
            my_res = myport.analyze(my, hs, recs_by_code, extra, port, cash, series, ix)
        except Exception as e:  # noqa: BLE001
            log.warning("내 포트폴리오 분석 실패: %s", e)
    try:
        gurus.fetch(sess, out_dir / "gurus.json")
    except Exception as e:  # noqa: BLE001
        log.warning("13F 수집 실패: %s", e)

    # 6-3) 고수익형(지수 2배 + 200일 규칙)의 지금 신호 --------------------
    aggr = None
    try:
        sigs = {"ndx": backtest_lev.current([(r[0], r[4]) for r in us.fetch_daily(".NDX", 700, index=True)]),
                "kospi": backtest_lev.current([(r[0], r[4]) for r in market.fetch_daily(sess, "KOSPI", 420)])}
        aggr = {"weights": backtest_lev.MIX, "signal": sigs, "etf": [
            {"code": c, "name": by_code[c]["name"], "price": by_code[c]["price"], "change_pct": by_code[c]["change_pct"]}
            for c in ("409820", "418660") if c in by_code]}
        log.info("고수익형 신호: %s", sigs)
    except Exception as e:  # noqa: BLE001
        log.warning("고수익형 신호 실패: %s", e)
    if hot_now:
        cal = {}
        try:
            cal = yahoo_us.earnings([x["code"] for x in hot_now["rows"] if x["act"] != "sell"])
        except Exception as e:  # noqa: BLE001
            log.warning("실적 발표일: %s", e)
        hot.explain(hot_now, {r["code"]: r for r in (usd or {}).get("recs", [])}, cal, hot.load_notes(today.date()))
        hot_now["fx"] = ((usd or {}).get("fx") or {}).get("usdkrw")
    # 6-4) 1억 원으로 세 포트폴리오를 따라 샀다면(내 포트폴리오 탭) ------------------------
    try:
        have = {r["code"]: r["_daily"] for r in both if r.get("_daily")}
        want = [{"code": r["code"], "m": m, "rcode": r.get("rcode"), "name": r["name"], "w": r["weight_pct"]}
                for m, rs in (("KR", recs), ("US", (usd or {}).get("recs") or [])) for r in rs if r["weight_pct"] > 0]
        want = (want or None) if usd else None
        books = (("follow", want, follow.BAND), ("follow_aggr", follow.aggr_want(want, aggr), follow.BAND), ("follow_hot", follow.hot_want(hot_now), 999))
    except Exception as e:  # noqa: BLE001
        log.warning("따라 하기 목록 실패: %s", e)
        books = ()
    for name, w, band in books:      # 초고수익형은 종목이 바뀔 때만 비중을 맞춘다(band)
        try:
            follow.update(out_dir / f"{name}.json", today, now_kst(), w,
                          lambda c, m, rc: have.get(c) or (us.fetch_daily(rc) if m == "US" else market.fetch_daily(sess, c, 300)),
                          {**index_daily, "NASDAQ": (usd or {}).get("ndq") or []}, ((usd or {}).get("fx") or {}).get("usdkrw"), band)
        except Exception as e:  # noqa: BLE001
            log.warning("따라 하기 장부 실패(%s): %s", name, e)

    # 7) 저장 -------------------------------------------------------------
    sdir = out_dir / "stock"
    sdir.mkdir(parents=True, exist_ok=True)
    hist_dir.mkdir(parents=True, exist_ok=True)
    chart_days = cfg_set["collect"]["chart_days"]
    live = set()
    for r in recs:
        daily = r.pop("_daily", None)
        r.pop("_deriv", None)
        fr = r.pop("_fin_rows", None) or []
        r["fin_hist"] = [{k: x.get(k) for k in ("year", "revenue", "op", "ni_parent", "ocf", "capex", "dps", "equity_parent")}
                         for x in fr]
        r["has_chart"] = bool(daily)
        r["_spark"] = [round(x[4]) for x in daily[-120::3]] if daily else None
        detail = {**r, "chart": daily[-chart_days:] if daily else None}
        (sdir / f"{r['code']}.json").write_text(json.dumps(clean(detail), ensure_ascii=False, allow_nan=False),
                                                encoding="utf-8")
        live.add(r["code"])
    for p in sdir.glob("*.json"):
        if p.stem not in live:
            p.unlink()

    def brief(r):
        sc = r["score"]
        pl = r.get("plan") or {}
        ent = pl.get("entries") or []
        return {
            "code": r["code"], "name": r["name"], "market": r["market"], "sector": r["sector"], "club": r["club"],
            "club_sector": r.get("club_sector"), "rank": r["rank"], "price": r["price"], "change_pct": r["change_pct"],
            "mcap_eok": r["mcap_eok"], "per": r["per"], "pbr": r["pbr"], "fwd_per": r["fwd_per"], "roe": r["roe"],
            "div_yield": r["div_yield"], "target": r["target"], "target_source": r["target_source"],
            "weight_pct": r["weight_pct"], "bucket": r.get("bucket"), "weight_why": r.get("weight_why"),
            "group": r.get("group"), "is_holdco": r.get("is_holdco"), "summary": (r.get("summary") or [])[:2],
            "masters": ({k: [r["masters"][k]["met"], r["masters"][k]["met"] + r["masters"][k]["not_met"]]
                         for k in ("graham", "buffett", "lynch")} | {"ratio": r["masters"]["ratio"]}) if r.get("masters") else None,
            "fscore": [r["fscore"]["score"], r["fscore"]["known"]] if r.get("fscore") else None,
            "gate": r.get("gate"), "pick": r.get("pick"),
            "thesis": r["thesis"], "mos_pct": r.get("mos_pct"), "intrinsic": r.get("intrinsic"),
            "alpha": {"surprise": r.get("surprise_pct"), "surprise_q": r.get("surprise_q"), "q_op_yoy": r.get("q_op_yoy"),
                      "last_q": r.get("last_q"), "orders": (r.get("orders") or {}).get("count"),
                      "orders_pct": (r.get("orders") or {}).get("sum_pct_of_sales"), "revision": r.get("revision_pct"),
                      "quality_ok": not sc.get("quality_fails"), "knife": sc.get("falling_knife"),
                      "low_vol": (r.get("vol_annual") or 99) <= 30},
            "ret_1w": r.get("ret_1w"), "ret_1m": r.get("ret_1m"), "ret_3m": r["ret_3m"], "ret_6m": r.get("ret_6m"),
            "ret_12m": r.get("ret_12m"), "range_pos": r["range_pos"], "vol_annual": r.get("vol_annual"),
            "spark": r.get("_spark"),
            "comps": {k: (None if v["score"] is None else round(v["score"])) for k, v in sc["components"].items()},
            "plan": ({"entry1": ent[0]["price"] if ent else None, "entry3": ent[-1]["price"] if ent else None,
                      "stop": pl.get("stop"), "tp1": pl.get("tp1"), "tp2": pl.get("tp2")} if pl else None),
            "score": {k: sc[k] for k in ("total", "grade", "grade_emoji", "grade_label", "reason", "upside_pct",
                                         "coverage", "flags", "why")},
        }

    price_dates = sorted({str(r["price_time"])[:10] for r in recs if r.get("price_time")})
    meta = {
        "generated_at": today.strftime("%Y-%m-%d %H:%M KST"),
        "price_as_of": price_dates[-1] if price_dates else None,
        "universe": {"listed": len(listing), "analyzed": len(recs), "excluded": excluded, "filters": ucfg},
        "sheet": {"rows": sheet_stats["rows"], "club_stocks": len(club), "excluded": sheet_stats["foreign_or_no_ticker"]} if sheet_stats else None,
        "dart_enabled": dart.enabled, "market": idx, "cash": cash, "macro": mac, "index_series": index_series,
        "portfolio": port, "my": my_res, "aggr": aggr, "hot": hot_now,
        "grade_counts": {g: sum(1 for r in recs if r["score"]["grade"] == g) for g in scoring.GRADES},
        "revision_snapshot_age_days": snap["_age"] if snap else None,
        "config": cfg_sc, "research": {"top": cfg_rs["limits"]["deep_dive"], "skip": cfg_rs["conflict"]["maker"]},      # 다음에 AI 가 조사할 종목을 화면에서 셀 때 쓴다
    }
    sec_out = {k: {kk: vv for kk, vv in v.items() if kk != "codes"} for k, v in secstats.items()}
    if usd:
        us_out = {"generated_at": meta["generated_at"], "fx": usd["fx"],
                  "stocks": [us.brief(r) for r in sorted(usd["recs"], key=lambda r: -((r.get("pick") or {}).get("score") or 0))]}
        (out_dir / "us.json").write_text(json.dumps(clean(us_out), ensure_ascii=False, allow_nan=False), encoding="utf-8")
        udir = out_dir / "us"
        udir.mkdir(exist_ok=True)
        for r in usd["recs"]:
            (udir / f"{sec_us.symbol(r['code'])}.json").write_text(json.dumps(clean(us.detail(r)), ensure_ascii=False, allow_nan=False), encoding="utf-8")
    payload = {"meta": meta, "sectors": sec_out, "stocks": [brief(r) for r in recs]}
    (out_dir / "latest.json").write_text(json.dumps(clean(payload), ensure_ascii=False, allow_nan=False),
                                         encoding="utf-8")
    # 오늘의 포트폴리오 요약(작은 파일, 저장소에 커밋 → 스프레드시트 등 외부에서 바로 읽기)
    picks = [r for r in recs if r["weight_pct"] > 0]
    pf = {"generated_at": meta["generated_at"], "cash_pct": cash["cash_pct"], "cash_steps": cash.get("steps"),
          "allocation": port["allocation"], "sectors": port["sectors"], "log": port["log"], "rules": port["rules"],
          "concentration": port.get("concentration"), "risk": port.get("risk"), "ai": port["ai"], "aggr": aggr, "hot": hot_now,
          "stocks": [{"code": r["code"], "name": r["name"], "sector": r["sector"], "bucket": r["bucket"],
                      "weight_pct": r["weight_pct"], "weight_why": r.get("weight_why"), "price": r["price"],
                      "target": r["target"], "target_source": r["target_source"], "total": r["score"]["total"], "pick": r.get("pick"),
                      "grade": r["score"]["grade"], "grade_label": r["score"]["grade_label"], "reason": r["score"]["reason"], "is_holdco": r.get("is_holdco"),
                      "plan": r.get("plan")} for r in sorted(picks, key=lambda x: -x["weight_pct"])]}
    if port.get("us"):
        pf["us"] = {"fx": (usd or {}).get("fx"), "index_etf_pct": port["us"]["index_etf_pct"], "sectors": port["us"]["sectors"],
                    "log": port["us"]["log"], "rules": port["us"]["rules"], "error": port["us"].get("error")}
        pf["stocks"] += [{**{k: r.get(k) for k in ("code", "name", "sector", "bucket", "weight_pct", "weight_why", "price", "target",
                                                   "pick", "plan")}, "total": r["score"]["total"], "grade": r["score"]["grade"], "grade_label": r["score"]["grade_label"], "reason": r["score"]["reason"], "market": "US", "currency": "USD"}
                         for r in sorted((usd or {}).get("recs", []), key=lambda x: -x["weight_pct"]) if r["weight_pct"] > 0]
    (out_dir / "portfolio.json").write_text(json.dumps(clean(pf), ensure_ascii=False, indent=1, allow_nan=False),
                                            encoding="utf-8")
    old_prices = out_dir / "prices"  # 이전 버전 차트 폴더 정리
    if old_prices.exists():
        for p in old_prices.glob("*.json"):
            p.unlink()
        old_prices.rmdir()

    snap_today = {"date": today.strftime("%Y-%m-%d"),
                  "items": {r["code"]: {"eps": {y: v.get("eps") for y, v in r["annual"].items() if v.get("estimate")},
                                        "q": {k: v.get("op_income") for k, v in (r.get("quarters") or {}).items()
                                              if v.get("estimate") and v.get("op_income") is not None},
                                        "target_cons": r["target_cons"]} for r in recs}}
    hp = hist_dir / f"{snap_today['date']}.json"
    if not (webcache.reusing() and hp.exists()):      # 다시 계산할 때는 그날의 기록을 고치지 않는다
        hp.write_text(json.dumps(clean(snap_today), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    keep = today.replace(tzinfo=None) - timedelta(days=cfg_set["collect"]["history_keep_days"])
    for p in hist_dir.glob("*.json"):
        try:
            if datetime.strptime(p.stem, "%Y-%m-%d") < keep:
                p.unlink()
        except ValueError:
            pass

    log.info("완료: 분석 %d종목, 🟢%d 🟡%d ⚪%d 🔴%d, 권장 현금 %.0f%%", len(recs), *meta["grade_counts"].values(),
             cash["cash_pct"])
    if webcache.reusing():
        log.info("받아 둔 응답 %d건을 다시 씀 · 새로 받은 주소 %d건", webcache.hits, webcache.misses)
    else:
        n = webcache.save()
        if n:
            log.info("다음에 다시 계산할 때 쓸 응답 %d건을 남김", n)
    webcache.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
