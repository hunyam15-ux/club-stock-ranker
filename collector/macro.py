"""매크로 불안요소(모임 자료의 '불안요소': 금리 · 하이일드 스프레드).

FRED 공개 CSV(키 불필요)  https://fred.stlouisfed.org/graph/fredgraph.csv?id=...
  BAMLH0A0HYM2       미국 하이일드 스프레드(OAS, %)  — 일간
  DGS10              미국 10년물 국채금리(%)          — 일간
  IRLTLT01KRM156N    한국 10년물 국채금리(%)          — 월간
한국은행 ECOS(일간) — k-skill(NomaDamas, MIT) bok-ecos-stats 스킬의 호출 방식(무가입 데모 키 'sample', 호출당 10행)을 따름
  817Y002/D/010200000  국고채 3년(%)
  817Y002/D/010210000  국고채 10년(%)  → 있으면 FRED 월간 값 대신 쓴다(더 최신)
  722Y001/D/0101000    한국은행 기준금리(%)
가져오지 못하면 해당 항목은 N/A, 현금 비중 가감에서 빠진다.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta

from .util import get, log, now_local, to_num

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
SERIES = {
    "hy_spread": ("BAMLH0A0HYM2", "미국 하이일드 스프레드"),
    "us10y": ("DGS10", "미국 10년물 금리"),
    "kr10y": ("IRLTLT01KRM156N", "한국 10년물 금리(월간)"),
}


def fetch_series(sess, sid: str, days: int = 400) -> list[tuple[str, float]]:
    start = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
    # FRED는 브라우저형 User-Agent 요청을 막는다(2026-11 확인) → 일반 클라이언트 UA로 요청
    r = get(sess, FRED, params={"id": sid, "cosd": start}, timeout=60, headers={"User-Agent": "curl/8.5.0"})
    rows = []
    for row in csv.reader(io.StringIO(r.text)):
        if len(row) < 2 or not row[0][:4].isdigit():
            continue
        v = to_num(row[1])
        if v is not None:
            rows.append((row[0], v))
    if not rows:
        raise RuntimeError(f"{sid}: 데이터 없음")
    return rows


ECOS = "https://ecos.bok.or.kr/api/StatisticSearch"
ECOS_SERIES = {
    "kr10y": ("817Y002", "010210000", "한국 국고채 10년"),
    "kr3y": ("817Y002", "010200000", "한국 국고채 3년"),
    "base_rate": ("722Y001", "0101000", "한국은행 기준금리"),
}


def fetch_ecos(sess, stat: str, item: str, days: int = 20) -> list[tuple[str, float]]:
    import os
    key = os.environ.get("ECOS_API_KEY", "").strip() or "sample"
    end = now_local()
    start = end - timedelta(days=days)
    n = 10 if key == "sample" else 400
    url = f"{ECOS}/{key}/json/kr/1/{n}/{stat}/D/{start:%Y%m%d}/{end:%Y%m%d}/{item}"
    js = get(sess, url, timeout=30, headers={"User-Agent": "club-stock-ranker/1.0 (+k-skill bok-ecos-stats)"}).json()
    rows = (js.get("StatisticSearch") or {}).get("row") or []
    out = []
    for r in rows:
        v = to_num(r.get("DATA_VALUE"))
        t = str(r.get("TIME") or "")
        if v is not None and len(t) == 8:
            out.append((f"{t[:4]}-{t[4:6]}-{t[6:]}", v))
    if not out:
        raise RuntimeError(f"ECOS {stat}/{item}: {str(js)[:120]}")
    return sorted(out)


def _change(rows, days):
    if not rows:
        return None
    last_d = datetime.strptime(rows[-1][0], "%Y-%m-%d")
    target = last_d - timedelta(days=days)
    past = [v for d, v in rows if datetime.strptime(d, "%Y-%m-%d") <= target]
    return rows[-1][1] - past[-1] if past else None


def fetch_macro(sess) -> dict:
    out = {}
    for key, (sid, label) in SERIES.items():
        try:
            rows = fetch_series(sess, sid)
            vals = [v for _, v in rows[-260:]]
            out[key] = {"label": label, "value": rows[-1][1], "date": rows[-1][0],
                        "chg_1m": _change(rows, 30), "chg_3m": _change(rows, 91),
                        "high_1y": max(vals), "low_1y": min(vals)}
        except Exception as e:  # noqa: BLE001
            log.warning("매크로 %s 실패: %s", sid, e)
            out[key] = {"label": label, "value": None}
    for key, (stat, item, label) in ECOS_SERIES.items():
        try:
            rows = fetch_ecos(sess, stat, item, 20 if key != "base_rate" else 120)
            prev = out.get(key) or {}
            out[key] = {**prev, "label": label + "(한국은행 ECOS)", "value": rows[-1][1], "date": rows[-1][0],
                        "source": "ECOS"}
        except Exception as e:  # noqa: BLE001
            log.warning("ECOS %s 실패(FRED 값 유지): %s", key, e)
    return out


def macro_adjust(m: dict, cfg: dict) -> tuple[int, list[str]]:
    """현금 비중 가감(%p)과 사유."""
    adj, why = 0, []
    hy = (m or {}).get("hy_spread") or {}
    if hy.get("value") is not None:
        if hy["value"] >= cfg["hy_spread_high"]:
            adj += cfg["hy_spread_high_adj"]
            why.append(f"하이일드 스프레드 {hy['value']:.2f}% ≥ {cfg['hy_spread_high']}% (+{cfg['hy_spread_high_adj']}%p)")
        if (hy.get("chg_1m") or 0) >= cfg["hy_spread_jump"]:
            adj += cfg["hy_spread_jump_adj"]
            why.append(f"하이일드 스프레드 1개월 +{hy['chg_1m']:.2f}%p 확대 (+{cfg['hy_spread_jump_adj']}%p)")
    us = (m or {}).get("us10y") or {}
    if us.get("value") is not None and us["value"] >= cfg["us10y_high"]:
        adj += cfg["us10y_high_adj"]
        why.append(f"미국 10년물 {us['value']:.2f}% ≥ {cfg['us10y_high']}% (+{cfg['us10y_high_adj']}%p)")
    return adj, why
