"""장중 시세 스냅샷 → live.json ('live' 브랜치). 국내·미국 장중에는 한 작업이 10분 간격으로 반복한다(intraday.yml).

전 종목 현재가·등락률은 네이버 시가총액 목록(페이지당 100종목, 코스피+코스닥 약 30회 요청)으로 한 번에 받고,
지수는 지수 기본정보로 받는다. 사이트는 이 파일을 1분마다 다시 읽어 화면의 가격만 바꾼다(점수는 장 마감 후 갱신).
"""
from __future__ import annotations

import argparse
import json
from datetime import timedelta
from pathlib import Path

from . import universe
from .util import get, log, now_kst, session, to_num

BASE_URL = "https://hunyam15-ux.github.io/club-stock-ranker/data/day_base.json"
INDEX_URL = "https://m.stock.naver.com/api/index/{sym}/basic"


def snapshot(sess) -> dict:
    lst = universe.fetch_listing(sess)
    q = {}
    for it in lst:
        if it.get("code") and it.get("price"):
            q[it["code"]] = [it["price"], it.get("change_pct"), it.get("mcap_eok")]
    idx = {}
    for sym in ("KOSPI", "KOSDAQ"):
        try:
            js = get(sess, INDEX_URL.format(sym=sym), timeout=15).json()
            idx[sym] = {"value": to_num(js.get("closePrice")), "chg": to_num(js.get("compareToPreviousClosePrice")),
                        "chg_pct": to_num(js.get("fluctuationsRatio")), "status": js.get("marketStatus"),
                        "at": js.get("localTradedAt")}
        except Exception as e:  # noqa: BLE001
            log.warning("지수 %s 실패: %s", sym, e)
    usq = {}
    try:
        from . import us
        usq = us.live_quotes()
    except Exception as e:  # noqa: BLE001
        log.warning("해외 시세 실패: %s", e)
    day = None
    try:
        from . import daytrade
        base = get(sess, BASE_URL, params={"t": now_kst().strftime("%Y%m%d%H")}, timeout=20).json()
        day = daytrade.intraday(sess, lst, base)
    except Exception as e:  # noqa: BLE001
        log.warning("테마 실패: %s", e)
    times = sorted(t for t in (it.get("price_time") for it in lst) if t)
    return {"at": now_kst().strftime("%Y-%m-%dT%H:%M:%S+09:00"), "traded_at": times[-1] if times else None,
            "status": (idx.get("KOSPI") or {}).get("status"), "n": len(q), "idx": idx, "q": q, "us": usq, "day": day}


def next_wait(now, status: str | None = None) -> int:
    """다음 갱신까지 몇 초 쉴지. 0 이면 끝(국내도 미국도 장이 아님·휴장일)."""
    m = now.hour * 60 + now.minute
    if now.weekday() < 5 and 8 * 60 + 20 <= m < 15 * 60 + 40:
        if m < 9 * 60 + 1:
            return (9 * 60 + 1 - m) * 60
        if m >= 9 * 60 + 15 and m < 15 * 60 + 20 and str(status or "").upper() != "OPEN":
            return 0
        return 600
    from . import hot
    ny = now.astimezone(hot.NY)
    m = ny.hour * 60 + ny.minute
    if ny.weekday() >= 5 or ny.strftime("%Y-%m-%d") in hot.holidays(ny.year) or m < 9 * 60 or m >= 16 * 60 + 15:
        return 0
    return (9 * 60 + 31 - m) * 60 if m < 9 * 60 + 31 else 600


def stale(pf: dict, now) -> str:
    """추천(portfolio.json)이 마지막으로 끝난 장보다 옛날 것이면 그 까닭. GitHub 예약이 몇 시간씩 늦거나 빠진 날 intraday.yml 이 갱신을 대신 부른다."""
    from . import hot

    def last(t, hhmm: str, off=()) -> str:
        d = t.date() - timedelta(days=t.strftime("%H:%M") < hhmm)
        while d.weekday() >= 5 or d.isoformat() in off:
            d -= timedelta(days=1)
        return d.isoformat()
    ny, at = now.astimezone(hot.NY), pf.get("generated_at") or ""
    us, kr = last(ny, "16:15", hot.holidays(ny.year) + hot.holidays(ny.year - 1)), last(now, "17:30")      # 국내는 16:40 예약에 먼저 기회를 준다
    if ((pf.get("hot") or {}).get("last") or at[:10]) < us:
        return f"미국 {us} 종가 반영 전"
    return f"국내 {kr} 마감 반영 전" if at[:16] < f"{kr} 15:40" else ""


def main(argv=None) -> int:
    import logging
    ap = argparse.ArgumentParser()
    ap.add_argument("--stale", help="portfolio.json 을 보고 갱신이 필요하면 까닭을 출력(최신이면 아무것도 출력하지 않음)")
    ap.add_argument("--wait", help="live.json 을 보고 다음 갱신까지 쉴 초를 출력")
    ap.add_argument("--out", default="live.json")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if a.stale:
        print(stale(json.loads(Path(a.stale).read_text(encoding="utf-8")), now_kst()))
        return 0
    if a.wait:
        try:
            st = json.loads(Path(a.wait).read_text(encoding="utf-8")).get("status")
        except Exception:  # noqa: BLE001
            st = "OPEN"          # 이번에 실패했으면 한 번 더 해 본다
        print(next_wait(now_kst(), st))
        return 0
    snap = snapshot(session())
    if snap["n"] < 1000:
        log.error("시세가 %d종목뿐 → 올리지 않음", snap["n"])
        return 3
    Path(a.out).write_text(json.dumps(snap, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log.info("live.json: %d종목 · %s · %s", snap["n"], snap["traded_at"], snap["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
