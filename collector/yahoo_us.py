"""미국 주식 애널리스트 추정치: 야후 파이낸스(yfinance) → data/us_est.json

yahoo-finance-mcp 같은 MCP 서버들이 쓰는 것과 같은 yfinance 를 직접 부른다(키 없음, 야후의 비공식 경로라 막힐 수 있다).
- fwd_rev_g: 다음 회계연도 매출 증가율 추정치 / fwd_eps_g: 다음 회계연도 주당순이익 증가율 추정치
- rev90: 다음 회계연도 주당순이익 추정치가 90일 전보다 얼마나 올랐나(추정치 상향·하향)
- 하루 못 받아도 14일 안의 마지막 값을 쓴다(값마다 받은 날짜 at 을 남김).
"""
from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from .sec_us import symbol
from .util import log

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data" / "us_est.json"
KEEP_DAYS = 14


def _v(df, row, col):
    try:
        x = float(df.loc[row, col])
        return x if math.isfinite(x) else None
    except Exception:  # noqa: BLE001
        return None


def parse(rev, eps, trend) -> dict:
    """야후 표 세 장 → 숫자. 기준값이 0 이하(적자)면 증가율은 내지 않는다."""
    e0, e1 = _v(eps, "0y", "avg"), _v(eps, "+1y", "avg")
    old = _v(trend, "+1y", "90daysAgo")
    n = _v(rev, "+1y", "numberOfAnalysts")
    try:
        cur = str(eps.loc["+1y", "currency"])
    except Exception:  # noqa: BLE001
        cur = None
    return {"cur": cur, "rev_g0": _v(rev, "0y", "growth"), "fwd_rev_g": _v(rev, "+1y", "growth"), "fwd_eps": e1, "eps0": e0,
            "fwd_eps_g": e1 / e0 - 1 if e0 and e1 is not None and e0 > 0 else None,
            "rev90": e1 / old - 1 if old and e1 is not None and old > 0 else None, "n": int(n) if n else None}


ROWS = {"revenue": ("i", "Total Revenue"), "gross_profit": ("i", "Gross Profit"), "op": ("i", "Operating Income"),
        "ni_parent": ("i", "Net Income Common Stockholders", "Net Income"), "eps": ("i", "Diluted EPS", "Basic EPS"),
        "ocf": ("c", "Operating Cash Flow"), "capex": ("c", "Capital Expenditure"), "div_total": ("c", "Common Stock Dividend Paid", "Cash Dividends Paid"),
        "assets": ("b", "Total Assets"), "liabilities": ("b", "Total Liabilities Net Minority Interest"), "equity_parent": ("b", "Common Stock Equity", "Stockholders Equity"),
        "equity": ("b", "Total Equity Gross Minority Interest", "Stockholders Equity"), "current_assets": ("b", "Current Assets"),
        "current_liabilities": ("b", "Current Liabilities"), "noncurrent_liabilities": ("b", "Total Non Current Liabilities Net Minority Interest"),
        "inventories": ("b", "Inventory")}


def rows_from(i, b, c) -> list[dict]:
    """야후 손익·재무상태·현금흐름 표 → SEC 와 같은 모양의 연도별 행(접수일은 모르므로 아주 옛날로 둔다)."""
    T, out = {"i": i, "b": b, "c": c}, []
    for col in sorted(x for x in i.columns if x in b.columns):
        end = str(col)[:10]
        r = {"year": (date.fromisoformat(end) - timedelta(days=15)).year, "end": end, "filed": "1900-01-01", "dps": None}
        for k, (t, *names) in ROWS.items():
            r[k] = next((v for v in (_v(T[t], n, col) for n in names) if v is not None), None)
        for k in ("capex", "div_total"):
            r[k] = abs(r[k]) if r[k] is not None else None
        if r["ni_parent"] is not None and r["assets"]:
            out.append(r)
    return out


def statements(code: str) -> dict | None:
    import yfinance as yf
    try:
        t = yf.Ticker(symbol(code))
        rows = rows_from(t.income_stmt, t.balance_sheet, t.cashflow)
        cur = t.info.get("financialCurrency")
        return {"cur": cur, "rows": rows} if rows and cur else None
    except Exception as e:  # noqa: BLE001
        log.debug("야후 재무 %s: %s", code, e)
        return None


def fetch_all(codes: list[str], today: datetime, workers: int = 4, rest: list[str] = (), budget: int = 200) -> dict[str, dict]:
    """codes 는 날마다, rest(작은 회사)는 받은 지 오래된 것부터 budget 종목씩 돌아가며 받는다"""
    import yfinance as yf
    from yfinance.exceptions import YFRateLimitError
    keep = json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {}
    stop = []

    def one(c):
        if stop:
            return c, None
        try:
            t = yf.Ticker(symbol(c))
            d = parse(t.revenue_estimate, t.earnings_estimate, t.eps_trend)
            return c, d if any(d[k] is not None for k in ("fwd_rev_g", "fwd_eps")) else {}
        except YFRateLimitError:
            stop.append(c)
        except Exception as e:  # noqa: BLE001
            log.debug("야후 %s: %s", c, e)
        return c, None
    ok = 0
    todo = [*codes, *sorted(rest, key=lambda c: (keep.get(c) or {}).get("at", ""))[:budget]]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for c, d in ex.map(one, todo):
            if d:
                keep[c] = {k: round(v, 4) if isinstance(v, float) else v for k, v in d.items()} | {"at": today.strftime("%Y-%m-%d")}
                ok += 1
    lim = today.date().toordinal() - KEEP_DAYS
    live = {*codes, *rest}
    keep = {c: d for c, d in sorted(keep.items()) if c in live and date.fromisoformat(d["at"]).toordinal() >= lim}
    STORE.write_text(json.dumps(keep, ensure_ascii=False, separators=(",", ":")).replace("},", "},\n"), encoding="utf-8")
    log.info("야후 추정치: %d/%d 받음%s · 보관 %d", ok, len(todo), " (호출 제한에 걸려 멈춤)" if stop else "", len(keep))
    return keep


def earnings(codes: list[str]) -> dict[str, dict]:
    """다음 실적 발표일 {코드: {date, est(예상일인가)}}. 못 받은 종목은 빠진다"""
    import yfinance as yf
    out = {}
    for c in codes:
        try:
            q = yf.Ticker(symbol(c)).calendar or {}
            d = q.get("Earnings Date") or []
            if d:
                out[c] = {"date": str(min(d))[:10], "est": bool(q.get("Is Earnings Date Estimate"))}
        except Exception as e:  # noqa: BLE001
            log.debug("실적 발표일 %s: %s", c, e)
    return out
