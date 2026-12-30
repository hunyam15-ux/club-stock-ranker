"""미국 상장사 재무: SEC EDGAR 공시(XBRL companyfacts) → data/fin_us/<심볼>.json

sec-edgar-mcp 같은 미국 공시 MCP 서버들이 부르는 것과 같은 공개 API(data.sec.gov, 키 없음)를 직접 부른다.
- 연간: 10-K · 20-F · 40-F 에 '처음 실린' 값과 접수일(filed). 백테스트는 그날까지 접수된 숫자만 쓴다(나중에 고친 숫자는 쓰지 않음).
- 분기: 10-Q 의 3개월 매출·순이익, 4분기는 연간 − 9개월 누적. 분기 보고를 하지 않는 외국 기업은 연간만 있다.
- 통화는 회사가 공시한 통화(cur). 달러가 아니면 비율을 낼 때 환율로 바꾼다(FRED).
- 심볼 → 회사번호(CIK)는 data/cik.json (edgartools 6.8.0, MIT 에 든 SEC 회사 목록에서 뽑음). 새로 상장해 목록에 없는 회사는 야후 공시 링크에서 찾는다.
- SEC 공정 이용 규칙: 이름을 밝힌 User-Agent, 초당 10회 아래.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from .util import log

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data" / "fin_us"
UA = os.environ.get("SEC_USER_AGENT") or "club-stock-ranker hunyam15-ux"
FIRST = 2013
VERSION = 2

G, I = "us-gaap", "ifrs-full"
FLOW = {   # 항목: [(분류, 태그)…] 앞에 있을수록 먼저
    "revenue": [(G, "Revenues"), (G, "RevenueFromContractWithCustomerExcludingAssessedTax"), (G, "SalesRevenueNet"),
                (G, "RevenuesNetOfInterestExpense"), (G, "RevenueFromContractWithCustomerIncludingAssessedTax"), (G, "SalesRevenueGoodsNet"),
                (G, "RegulatedAndUnregulatedOperatingRevenue"), (G, "SalesRevenueServicesNet"), (G, "HealthCareOrganizationRevenue"),
                (G, "OperatingLeasesIncomeStatementLeaseRevenue"),
                (I, "Revenue"), (I, "RevenueFromContractsWithCustomers"), (I, "RevenueFromSaleOfGoods")],
    "gross_profit": [(G, "GrossProfit"), (I, "GrossProfit")],
    "op": [(G, "OperatingIncomeLoss"), (I, "ProfitLossFromOperatingActivities")],
    "ni_parent": [(G, "NetIncomeLoss"), (I, "ProfitLossAttributableToOwnersOfParent"), (G, "ProfitLoss"), (I, "ProfitLoss"),
                  (G, "NetIncomeLossAvailableToCommonStockholdersBasic")],
    "ocf": [(G, "NetCashProvidedByUsedInOperatingActivities"), (G, "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
            (I, "CashFlowsFromUsedInOperatingActivities")],
    "capex": [(G, "PaymentsToAcquirePropertyPlantAndEquipment"), (G, "PaymentsToAcquireProductiveAssets"), (G, "PaymentsForCapitalImprovements"),
              (G, "PaymentsToAcquireOtherProductiveAssets"), (G, "PaymentsToAcquireOtherPropertyPlantAndEquipment"),
              (G, "PaymentsToExploreAndDevelopOilAndGasProperties"),
              (I, "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"), (I, "PurchaseOfPropertyPlantAndEquipment"),
              (I, "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets")],
    "div_total": [(G, "PaymentsOfDividendsCommonStock"), (G, "PaymentsOfDividends"), (I, "DividendsPaidClassifiedAsFinancingActivities")],
}
STOCK = {
    "assets": [(G, "Assets"), (I, "Assets")],
    "liabilities": [(G, "Liabilities"), (I, "Liabilities")],
    "equity_parent": [(G, "StockholdersEquity"), (I, "EquityAttributableToOwnersOfParent"),
                      (G, "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"), (I, "Equity")],
    "equity": [(G, "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"), (G, "StockholdersEquity"), (I, "Equity"),
               (I, "EquityAttributableToOwnersOfParent")],
    "current_assets": [(G, "AssetsCurrent"), (I, "CurrentAssets")],
    "current_liabilities": [(G, "LiabilitiesCurrent"), (I, "CurrentLiabilities")],
    "noncurrent_liabilities": [(G, "LiabilitiesNoncurrent"), (I, "NoncurrentLiabilities")],
    "inventories": [(G, "InventoryNet"), (I, "Inventories")],
}
PER_SHARE = {"dps": [(G, "CommonStockDividendsPerShareDeclared"), (G, "CommonStockDividendsPerShareCashPaid"),
                     (I, "DividendsRecognisedAsDistributionsToOwnersPerShare")],
             "eps": [(G, "EarningsPerShareDiluted"), (G, "EarningsPerShareBasic"), (I, "DilutedEarningsLossPerShare"), (I, "BasicEarningsLossPerShare")]}
ANNUAL = ("10-K", "20-F", "40-F")
# 지주회사로 바꾸며 회사번호가 새로 생긴 곳: 옛 번호의 공시를 앞에 이어 붙인다(이름으로 한 번 더 확인)
PREV_CIK = {"XOM": (34088, "exxon"), "DIS": (1001039, "disney|twdc"), "BLK": (1364742, "blackrock"), "MRVL": (1058057, "marvell"),
            "APO": (1411494, "apollo"), "CI": (701221, "cigna")}
_lock, _last = threading.Lock(), [0.0]


def _get(url: str) -> dict | None:
    """초당 7회 아래로. 404(XBRL 없음)는 None."""
    for k in range(4):
        with _lock:
            w = _last[0] + 0.15 - time.time()
            if w > 0:
                time.sleep(w)
            _last[0] = time.time()
        r = requests.get(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip, deflate"}, timeout=60)
        if r.status_code == 404:
            return None
        if r.status_code in (429, 503):
            time.sleep(5 * (k + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("SEC 응답 지연")


def symbol(code: str) -> str:
    return re.sub(r"[ ./]+", "-", (code or "").strip().upper())


_cik: dict[str, int] = {}


def cik_of(code: str) -> int | None:
    if not _cik:
        _cik.update(json.loads((ROOT / "data" / "cik.json").read_text(encoding="utf-8")))
    s = symbol(code)
    if s not in _cik:
        try:      # 새로 상장한 회사: 야후가 주는 공시 링크 끝의 회사번호
            import yfinance as yf
            for f in yf.Ticker(s).sec_filings or []:
                tail = str(f.get("edgarUrl") or "").rsplit("_", 1)[-1]
                if tail.isdigit():
                    _cik[s] = int(tail)
                    break
        except Exception:  # noqa: BLE001
            pass
    return _cik.get(s)


# ------------------------------------------------------------------ XBRL → 작은 표
def _d(x: str) -> date:
    return date.fromisoformat(x)


def _days(f: dict) -> int:
    return (_d(f["end"]) - _d(f["start"])).days if f.get("start") else 0


def _currency(facts: dict) -> str | None:
    """공시 통화: 최근까지 쓰였고 해마다의 이익이 가장 많이 실린 통화(참고용으로 한 해만 달러로 바꿔 적는 회사가 있다)."""
    ends: dict[str, set] = {}
    for tax, tag in FLOW["ni_parent"] + STOCK["assets"]:
        for u, L in ((facts.get(tax) or {}).get(tag) or {}).get("units", {}).items():
            if len(u) == 3 and L:
                ends.setdefault(u, set()).update((x["end"], tag) for x in L)
    if not ends:
        return None
    top = max(e for v in ends.values() for e, _ in v)
    ok = [u for u, v in ends.items() if (_d(top) - _d(max(v)[0])).days < 200]
    return max(ok, key=lambda u: (len(ends[u]), u == "USD"))


def _first(facts: dict, tags, unit: str, keep) -> dict[str, tuple]:
    """{기말일: (접수일, 태그 순서, 값, 시작일)} — 같은 기말이면 먼저 접수된 것, 같은 날이면 앞 태그."""
    out: dict[str, tuple] = {}
    for k, (tax, tag) in enumerate(tags):
        for f in (((facts.get(tax) or {}).get(tag) or {}).get("units") or {}).get(unit) or []:
            if f.get("val") is None or not keep(f):
                continue
            cand = (f["filed"], k, f["val"], f.get("start"))
            if f["end"] not in out or cand[:2] < out[f["end"]][:2]:
                out[f["end"]] = cand
    return out


def _is_annual(f):
    return str(f.get("form") or "").startswith(ANNUAL)


def parse(js: dict) -> dict | None:
    facts = js.get("facts") or {}
    cur = _currency(facts)
    if not cur:
        return None
    ann = {k: _first(facts, t, cur, lambda f: _is_annual(f) and 340 <= _days(f) <= 385) for k, t in FLOW.items()}
    bal = {k: _first(facts, t, cur, lambda f: _is_annual(f) and not f.get("start")) for k, t in STOCK.items()}
    per = {k: _first(facts, t, f"{cur}/shares", lambda f: _is_annual(f) and 340 <= _days(f) <= 385) for k, t in PER_SHARE.items()}
    tot = _first(facts, [(G, "LiabilitiesAndStockholdersEquity"), (I, "EquityAndLiabilities")], cur, lambda f: _is_annual(f) and not f.get("start"))
    ends = sorted(e for e in set(ann["ni_parent"]) | set(ann["revenue"]) if e in bal["assets"] or e in tot)
    rows = []
    for e in ends:
        y = (_d(e) - timedelta(days=15)).year          # 52·53주 결산이 1월 초로 넘어가도 같은 회계연도로
        if y < FIRST:
            continue
        filed = min(x[e][0] for x in (*ann.values(), *bal.values()) if e in x)
        r = {"year": y, "end": e, "filed": filed, **{k: v[e][2] if e in v else None for k, v in {**ann, **bal, **per}.items()}}
        if r["assets"] is None:
            r["assets"] = tot[e][2]
        if r["liabilities"] is None and r["equity"] is not None:
            r["liabilities"] = r["assets"] - r["equity"]
        if r["noncurrent_liabilities"] is None and r["liabilities"] is not None and r["current_liabilities"] is not None:
            r["noncurrent_liabilities"] = r["liabilities"] - r["current_liabilities"]
        if r["dps"] is None and r["div_total"] is None:
            r["dps"] = 0.0                                 # 배당 항목 자체가 공시에 없음 = 배당 없음
        r["capex"] = abs(r["capex"]) if r["capex"] is not None else None
        if rows and rows[-1]["year"] == y:                 # 결산월을 바꾼 해: 나중 것만
            rows.pop()
        rows.append(r)
    # 분기
    qs: dict[str, dict] = {}
    for k in ("revenue", "ni_parent"):
        q3 = _first(facts, FLOW[k], cur, lambda f: 80 <= _days(f) <= 100)
        nine = _first(facts, FLOW[k], cur, lambda f: 255 <= _days(f) <= 290)
        full = _first(facts, FLOW[k], cur, lambda f: _is_annual(f) and 340 <= _days(f) <= 385)
        by_start = {v[3]: (e, v) for e, v in nine.items()}
        for e, v in full.items():                          # 4분기 = 연간 − 9개월
            if v[3] in by_start and (e not in q3 or q3[e][0] > v[0]):
                n = by_start[v[3]][1]
                q3[e] = (max(v[0], n[0]), 0, v[2] - n[2], None)
        for e, v in q3.items():
            if int(e[:4]) >= FIRST:
                d = qs.setdefault(e, {"filed": v[0]})
                d[k] = v[2]
                d["filed"] = max(d["filed"], v[0])
    q = [[e, d["filed"], d.get("revenue"), d.get("ni_parent")] for e, d in sorted(qs.items())]
    sh = None
    for tax, tag in (("dei", "EntityCommonStockSharesOutstanding"),):
        L = (((facts.get(tax) or {}).get(tag) or {}).get("units") or {}).get("shares") or []
        if L:
            sh = max(L, key=lambda x: (x["end"], x["filed"]))["val"]
    return {"v": VERSION, "cik": js.get("cik"), "name": js.get("entityName"), "cur": cur, "shares": sh, "rows": rows, "q": q}


def join(prev_js: dict | None, d: dict, name: str) -> dict:
    """옛 회사번호의 공시를 앞에 잇는다. 이름이 다르거나 통화가 다르면 그대로 둔다."""
    p = parse(prev_js) if prev_js and re.search(name, str(prev_js.get("entityName")), re.I) else None
    if not p or p["cur"] != d["cur"]:
        return d
    yr, en = {r["year"] for r in d["rows"]}, {q[0] for q in d["q"]}
    d["rows"] = sorted([r for r in p["rows"] if r["year"] not in yr] + d["rows"], key=lambda r: r["end"])
    d["q"] = sorted([q for q in p["q"] if q[0] not in en] + d["q"])
    return d


# ------------------------------------------------------------------ 저장소
def load(code: str) -> dict | None:
    f = STORE / f"{symbol(code)}.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    return d if d.get("v") == VERSION else None


def refresh(codes: list[str], today: datetime, max_age: int = 7, budget: int = 9999, workers: int = 5) -> dict:
    """max_age 일보다 오래된(또는 없는) 종목만 다시 받는다. 오래된 것부터 budget 개까지."""
    STORE.mkdir(parents=True, exist_ok=True)
    old = []
    for c in dict.fromkeys(codes):
        d = load(c)
        at = d.get("updated") if d else ""
        if not at or (today.date() - _d(at)).days >= max_age:
            old.append((at, c))
    todo = [c for _, c in sorted(old)][:budget]
    res = {"ok": 0, "none": [], "err": []}

    def one(c):
        try:
            cik = cik_of(c)
            js = _get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json") if cik else None
            d = parse(js) if js else None
            if d and symbol(c) in PREV_CIK:
                d = join(_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{PREV_CIK[symbol(c)][0]:010d}.json"), d, PREV_CIK[symbol(c)][1])
            old_y = (load(c) or {}).get("y")
            if d and old_y:
                d["y"] = old_y
            if not d:
                (STORE / f"{symbol(c)}.json").write_text(json.dumps({"v": VERSION, "cik": cik, "rows": [], "q": [], "updated": today.strftime("%Y-%m-%d")}), encoding="utf-8")
                return c, "none"
            d["updated"] = today.strftime("%Y-%m-%d")
            (STORE / f"{symbol(c)}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            return c, "ok"
        except Exception as e:  # noqa: BLE001
            return c, f"err {str(e)[:80]}"
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for c, r in ex.map(one, todo):
            if r == "ok":
                res["ok"] += 1
            elif r == "none":
                res["none"].append(c)
            else:
                res["err"].append((c, r))
    log.info("SEC 재무: 대상 %d · 받음 %d · 자료 없음 %d · 실패 %d %s", len(todo), res["ok"], len(res["none"]), len(res["err"]), res["err"][:3])
    return res


def live(code: str, day: str) -> tuple[dict | None, str | None]:
    """오늘 점수에 쓸 재무와 출처. SEC 자료가 없거나 1년 반 넘게 묵었으면 야후 재무제표로 대신한다(백테스트에는 쓰지 않음)."""
    d = load(code) or {}
    if d.get("rows") and (_d(day) - _d(d["rows"][-1]["end"])).days <= 500:
        return d, "SEC"
    y = d.get("y")
    if y and y.get("rows"):
        return {"cur": y["cur"], "rows": y["rows"], "q": []}, "야후"
    return (d, "SEC") if d.get("rows") else (None, None)


def fill_yahoo(codes: list[str], today: datetime, max_age: int = 7) -> int:
    """SEC 가 비었거나 묵은 종목만 야후 재무제표를 받아 같은 파일의 y 에 둔다."""
    from . import yahoo_us
    day, n = today.strftime("%Y-%m-%d"), 0
    for c in codes:
        d = load(c) or {"v": VERSION, "cik": None, "rows": [], "q": [], "updated": day}
        fresh = d["rows"] and (_d(day) - _d(d["rows"][-1]["end"])).days <= 500
        if fresh or (d.get("y") and (_d(day) - _d(d["y"]["at"])).days < max_age):
            continue
        y = yahoo_us.statements(c)
        if y:
            d["y"] = {**y, "at": day}
            (STORE / f"{symbol(c)}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            n += 1
    if n:
        log.info("야후 재무제표로 채움: %d종목", n)
    return n


# ------------------------------------------------------------------ 그날 알 수 있던 숫자
def rows_asof(d: dict | None, asof: str) -> list[dict]:
    return [r for r in (d or {}).get("rows") or [] if r["filed"] <= asof]


def quarters_asof(d: dict | None, asof: str) -> list[list]:
    return [q for q in (d or {}).get("q") or [] if q[1] <= asof]


def _near(qs: list[list], end: str, back: int, col: int):
    t = _d(end) - timedelta(days=back)
    for q in reversed(qs):
        if abs((_d(q[0]) - t).days) <= 20:
            return q[col]
    return None


def growth_asof(d: dict | None, asof: str) -> dict:
    """최근 분기 매출 전년비(q_rev_g) · 최근 두 분기 평균 증가 속도(qoq_rev) · 전년비가 두 분기 전보다 빨라진 정도(accel, 계절 영향 없음).
    분기 보고가 없는 회사는 연간으로 대신한다."""
    out = {"q_rev_g": None, "qoq_rev": None, "accel": None}
    qs = [q for q in quarters_asof(d, asof) if q[2]]
    if qs and (_d(asof) - _d(qs[-1][0])).days <= 200:
        e, last = qs[-1][0], qs[-1][2]
        a, b = _near(qs, e, 365, 2), _near(qs, e, 182, 2)
        if a and a > 0:
            out["q_rev_g"] = last / a - 1
        if b and b > 0 and last > 0:
            out["qoq_rev"] = (last / b) ** 0.5 - 1
            c = _near(qs, e, 547, 2)                       # 여섯 분기 전 = 두 분기 전의 1년 전
            if c and c > 0 and a and a > 0:
                out["accel"] = (last / a) / (b / c) - 1
        return out
    rows = [r for r in rows_asof(d, asof) if r.get("revenue")]
    if len(rows) >= 2 and rows[-2]["revenue"] > 0 and (_d(asof) - _d(rows[-1]["end"])).days <= 500:
        g = rows[-1]["revenue"] / rows[-2]["revenue"] - 1
        out.update(q_rev_g=g, qoq_rev=(1 + g) ** 0.25 - 1 if g > -1 else None)
    return out


def four_quarters(d: dict | None, asof: str) -> float | None:
    """최근 네 분기 순이익 합(네 분기가 이어져 있고 최신일 때만)"""
    qs = [q for q in quarters_asof(d, asof) if q[3] is not None][-4:]
    if len(qs) == 4 and 250 <= (_d(qs[-1][0]) - _d(qs[0][0])).days <= 290 and (_d(asof) - _d(qs[-1][0])).days <= 200:
        return sum(q[3] for q in qs)
    return None


def ttm_ni(d: dict | None, asof: str) -> float | None:
    """최근 네 분기 순이익 합. 없으면 지난 회계연도."""
    x = four_quarters(d, asof)
    rows = rows_asof(d, asof)
    return x if x is not None else rows[-1].get("ni_parent") if rows else None


# ------------------------------------------------------------------ 환율(FRED, 일간)
FX_SERIES = {"EUR": ("DEXUSEU", 1), "GBP": ("DEXUSUK", 1), "AUD": ("DEXUSAL", 1), "JPY": ("DEXJPUS", -1), "CAD": ("DEXCAUS", -1),
             "CNY": ("DEXCHUS", -1), "CHF": ("DEXSZUS", -1), "TWD": ("DEXTAUS", -1), "BRL": ("DEXBZUS", -1), "DKK": ("DEXDNUS", -1),
             "INR": ("DEXINUS", -1), "MXN": ("DEXMXUS", -1), "SEK": ("DEXSDUS", -1), "NOK": ("DEXNOUS", -1), "HKD": ("DEXHKUS", -1),
             "SGD": ("DEXSIUS", -1), "ZAR": ("DEXSFUS", -1), "KRW": ("DEXKOUS", -1)}


class FX:
    """to_usd("TWD", "2024-05-31") → 그날(또는 직전) 1대만달러 = 몇 달러. 모르는 통화·날짜는 None."""

    def __init__(self, sess, days: int = 60):
        self.sess, self.days, self._s = sess, days, {}

    def to_usd(self, cur: str | None, day: str) -> float | None:
        if cur == "USD":
            return 1.0
        if cur not in FX_SERIES:
            return None
        if cur not in self._s:
            from . import macro
            try:
                self._s[cur] = macro.fetch_series(self.sess, FX_SERIES[cur][0], days=self.days)
            except Exception as e:  # noqa: BLE001
                log.warning("환율 %s: %s", cur, e)
                self._s[cur] = []
        import bisect
        L = self._s[cur]
        j = bisect.bisect_right(L, (day, float("inf"))) - 1
        if j < 0 or not L[j][1]:
            return None
        return L[j][1] if FX_SERIES[cur][1] == 1 else 1 / L[j][1]


def ratios(d: dict | None, day: str, mcap_usd: float, usd: float | None, financial: bool, price: float | None = None) -> dict:
    """그날까지 접수된 공시와 그날 시가총액으로: 이익·자산·잉여현금 수익률, F-스코어, 대가 점검표, 수익성."""
    from . import masters
    out = {"ep": None, "bp": None, "fcfy": None, "fscore": None, "masters": None, "roa": None, "margin": None, "debt_ratio": None, "fin_year": None, "loss": False, "ttm": False}
    rows = rows_asof(d, day)
    if not rows or (_d(day) - _d(rows[-1]["end"])).days > 600:      # 공시가 끊긴 회사
        return out
    last, cap = rows[-1], mcap_usd / usd if usd else None
    ni = ttm_ni(d, day)
    out["fscore"] = masters.fscore(rows)
    out["masters"] = masters.check(rows, cap, price if d.get("cur") == "USD" else None, cur=d.get("cur") or "USD", usd=usd)
    if cap:
        out["ep"] = ni / cap if ni is not None else None
        out["bp"] = last["equity_parent"] / cap if last.get("equity_parent") else None
        f3 = [r["ocf"] - r["capex"] for r in rows[-3:] if r.get("ocf") is not None and r.get("capex") is not None]
        out["fcfy"] = sum(f3) / len(f3) / cap if f3 and not financial else None
    if last.get("ni_parent") is not None and last.get("assets"):
        out["roa"] = last["ni_parent"] / last["assets"] * 100
    if last.get("op") is not None and last.get("revenue") and not financial:
        out["margin"] = last["op"] / last["revenue"] * 100
    if last.get("liabilities") is not None and (last.get("equity") or 0) > 0:
        out["debt_ratio"] = last["liabilities"] / last["equity"] * 100
    out["fin_year"], out["loss"], out["ttm"] = last["year"], ni is not None and ni <= 0, four_quarters(d, day) is not None
    return out
