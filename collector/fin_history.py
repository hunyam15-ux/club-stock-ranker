"""DART 사업보고서 여러 해 재무(2015 사업연도~) — 대가 점검표·퀄리티 게이트·백테스트에 쓴다.

계정 매핑과 '그 해 보고서가 없으면 다음 해 보고서의 전기 값' 규칙은
day-trader-skill-kr (sinkytiger, MIT, Copyright (c) 2026 Jake Schincariol) 의 krcommon/financials.py 를
옮겨 고친 것이다. 원본은 표준 라이브러리, 여기서는 requests 세션을 쓴다.

- fnlttSinglAcntAll.json 은 당기·전기 두 해를 준다 → 짝수 해 건너뛰며 불러 호출 수를 반으로 줄인다.
- alotMatter.json 은 당기·전기·전전기 세 해 배당을 준다 → 3년마다 부른다.
- 결과는 종목당 작은 JSON(data/fin/<code>.json)으로 저장소에 커밋한다. 지난 해 숫자는 바뀌지 않으니
  한 번 받으면 끝이고, 매 실행은 정해진 호출 예산(fin_call_budget) 안에서 빈 곳만 채운다.
- 접수번호 앞 8자리 = 접수일 → 백테스트에서 '그날 알 수 있던 숫자'만 쓰는 데 쓴다(시점 기준).
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path

from .util import get, log, to_num

BASE = "https://opendart.fss.or.kr/api"
FIRST_YEAR = 2015
ANNUAL = "11011"
VERSION = 2

# 표준 계정(접두어 ifrs-full_/ifrs_/dart_ 제거) → 항목. (표, 계정ID, 계정명)
ITEMS = {
    "revenue": (("IS", "CIS"), ("Revenue",), ("매출액", "영업수익", "수익(매출액)", "매출")),
    "gross_profit": (("IS", "CIS"), ("GrossProfit",), ("매출총이익", "매출총이익(손실)")),
    "op": (("IS", "CIS"), ("OperatingIncomeLoss",), ("영업이익", "영업이익(손실)")),
    "ni_parent": (("IS", "CIS"), ("ProfitLossAttributableToOwnersOfParent",), ()),
    "ni": (("IS", "CIS"), ("ProfitLoss",), ("당기순이익", "당기순이익(손실)")),
    "equity_parent": (("BS",), ("EquityAttributableToOwnersOfParent",), ()),
    "equity": (("BS",), ("Equity",), ("자본총계",)),
    "assets": (("BS",), ("Assets",), ("자산총계",)),
    "liabilities": (("BS",), ("Liabilities",), ("부채총계",)),
    "current_assets": (("BS",), ("CurrentAssets",), ("유동자산",)),
    "current_liabilities": (("BS",), ("CurrentLiabilities",), ("유동부채",)),
    "noncurrent_liabilities": (("BS",), ("NoncurrentLiabilities",), ("비유동부채",)),
    "inventories": (("BS",), ("Inventories",), ("재고자산",)),
    "ocf": (("CF",), ("CashFlowsFromUsedInOperatingActivities",), ("영업활동현금흐름", "영업활동으로인한현금흐름")),
    "capex": (("CF",), ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
                        "PurchaseOfPropertyPlantAndEquipment"), ("유형자산의취득",)),
    "eps": (("IS", "CIS"), ("BasicEarningsLossPerShare",), ("기본주당이익", "기본주당이익(손실)")),
}


class Budget:
    """실행 한 번에 쓸 DART 호출 수 한도(하루 2만 건 한도 안에서 나눠 채운다)."""

    def __init__(self, n: int):
        self.n = n
        self.used = 0
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            if self.used >= self.n:
                return False
            self.used += 1
            return True


def _base_id(a) -> str:
    a = str(a or "")
    for p in ("ifrs-full_", "ifrs_", "dart_"):
        if a.startswith(p):
            return a[len(p):]
    return a


def _pick(rows: list[dict], item: str, col: str):
    tables, ids, names = ITEMS[item]
    for sj in tables:
        for r in rows:
            if r.get("sj_div") == sj and _base_id(r.get("account_id")) in ids:
                v = to_num(r.get(col))
                if v is not None:
                    return v
        for r in rows:
            if r.get("sj_div") == sj and str(r.get("account_nm") or "").replace(" ", "") in names:
                v = to_num(r.get(col))
                if v is not None:
                    return v
    return None


def _row(rows: list[dict], col: str) -> dict:
    out = {k: _pick(rows, k, col) for k in ITEMS}
    if out["ni_parent"] is None:
        out["ni_parent"] = out["ni"]
    if out["equity_parent"] is None:
        out["equity_parent"] = out["equity"]
    if out["capex"] is not None:
        out["capex"] = abs(out["capex"])
    return out


class FinHistory:
    def __init__(self, sess, store: Path, key: str | None = None, budget: Budget | None = None):
        self.sess = sess
        self.store = store
        self.key = (key or os.environ.get("DART_API_KEY", "")).strip()
        self.budget = budget or Budget(4000)
        self._local = threading.local()
        store.mkdir(parents=True, exist_ok=True)

    def _sess(self):
        """스레드마다 따로 세션(연결 풀 경합으로 느려지는 것 방지)."""
        if not hasattr(self._local, "s"):
            from .util import session
            self._local.s = session() if self.sess is not None else None
        return self._local.s or self.sess

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    # ------------------------------------------------------------ 저장
    def load(self, code: str) -> dict:
        p = self.store / f"{code}.json"
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if d.get("v") == VERSION:
                    return d
            except ValueError:
                pass
        return {"v": VERSION, "code": code, "years": {}, "asked": {}, "div_asked": {}}

    def save(self, d: dict) -> None:
        (self.store / f"{d['code']}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")),
                                                      encoding="utf-8")

    # ------------------------------------------------------------ 호출
    def _call(self, name: str, **params) -> dict | None:
        if not self.budget.take():
            return None
        params["crtfc_key"] = self.key
        js = get(self._sess(), f"{BASE}/{name}.json", params=params, sleep=0.1, timeout=12, retries=1).json()
        st = str(js.get("status"))
        if st == "013":
            return {"list": []}
        if st == "020":  # 한도 초과
            self.budget.used = self.budget.n
            raise RuntimeError("DART 일일 한도 초과")
        if st != "000":
            raise RuntimeError(f"DART {name}: {st} {js.get('message')}")
        return js

    def _statements(self, corp: str, year: int):
        for fs in ("CFS", "OFS"):
            js = self._call("fnlttSinglAcntAll", corp_code=corp, bsns_year=str(year), reprt_code=ANNUAL, fs_div=fs)
            if js is None:
                return "budget"
            if js.get("list"):
                return {"fs": fs, "list": js["list"]}
        return None

    def update(self, code: str, corp: str, today: datetime) -> dict:
        """빈 해만 채운다. 반환: 저장된 기록(예산이 모자라면 일부만)."""
        d = self.load(code)
        last = today.year - 1
        years = d["years"]
        # 당기+전기 → 최근 해부터 2년씩: last, last-2, ... (최근 보고서가 아직 없으면 last-1 부터)
        today_s = today.strftime("%Y-%m-%d")
        ys = list(range(last, FIRST_YEAR - 1, -2))
        complete = True
        i = 0
        while i < len(ys):
            y = ys[i]
            i += 1
            have = str(y) in years and (y == FIRST_YEAR or str(y - 1) in years)
            asked = d["asked"].get(str(y))
            stale = bool(asked) and y == last and asked < f"{today.year}-04-15" <= today_s
            if have or (asked and not stale):
                if asked and y == last and str(y) not in years and ys[1:2] == [last - 2]:
                    ys = [last] + list(range(last - 1, FIRST_YEAR - 1, -2))
                continue
            got = self._statements(corp, y)
            if got == "budget":
                complete = False
                break
            d["asked"][str(y)] = today_s
            if not got:
                if y == last and ys[1:2] == [last - 2]:  # 최근 보고서 미제출 → 한 해 앞부터 다시 짝 맞추기
                    ys = [last] + list(range(last - 1, FIRST_YEAR - 1, -2))
                continue
            rows = got["list"]
            filed = str(rows[0].get("rcept_no") or "")[:8]
            cur = _row(rows, "thstrm_amount")
            cur.update(fs=got["fs"], filed=filed, src=y)
            years[str(y)] = {**years.get(str(y), {}), **{k: v for k, v in cur.items() if v is not None}}
            if y - 1 >= FIRST_YEAR and str(y - 1) not in years:
                prv = _row(rows, "frmtrm_amount")
                # 전기 값은 다음 해 보고서에서 왔지만, 그 해 자체 사업보고서는 법정 기한(결산 후 90일, 12월 결산이면 3/31)까지
                # 이미 나와 있었다 → 백테스트에서는 4/1 부터 알 수 있던 숫자로 본다(filed_est). 값은 정정 후 숫자일 수 있다.
                prv.update(fs=got["fs"], filed=f"{y}0401", filed_est=True, src=y)
                years[str(y - 1)] = {k: v for k, v in prv.items() if v is not None}
        # 배당: 3년마다 (재무를 다 채운 뒤에만 — 아니면 붙일 해가 없어 다시 묻지 않게 되므로)
        for y in [] if not complete else range(max(int(k) for k in years) if years else last, FIRST_YEAR - 1, -3):
            if str(y) in d["div_asked"]:
                if not (y == last and d["div_asked"][str(y)] < f"{today.year}-04-15" <= today_s):
                    continue
            js = self._call("alotMatter", corp_code=corp, bsns_year=str(y), reprt_code=ANNUAL)
            if js is None:
                break
            d["div_asked"][str(y)] = today.strftime("%Y-%m-%d")
            for col, yy in (("thstrm", y), ("frmtrm", y - 1), ("lwfr", y - 2)):
                dps = total = None
                for r in js.get("list") or []:
                    se = str(r.get("se") or "").replace(" ", "")
                    common = str(r.get("stock_knd") or "") == "보통주"
                    v = to_num(r.get(col))
                    if se.startswith("주당현금배당금") and common:
                        dps = v
                    elif se.startswith("현금배당금총액"):
                        total = v * 1e6 if v is not None else None
                if yy >= FIRST_YEAR and (str(yy) in years) and js.get("list"):
                    years[str(yy)]["dps"] = dps or 0.0
                    years[str(yy)]["div_total"] = total or 0.0
        d["updated"] = today.strftime("%Y-%m-%d")
        self.save(d)
        return d


def rows_of(d: dict, asof: str | None = None) -> list[dict]:
    """연도순 행 목록. asof(YYYYMMDD)를 주면 그날까지 접수된 보고서의 숫자만(시점 기준)."""
    out = []
    for y, r in sorted((d or {}).get("years", {}).items(), key=lambda kv: int(kv[0])):
        if asof and str(r.get("filed") or "99999999") > asof:
            continue
        out.append({**r, "year": int(y)})
    # 연속된 해만(중간이 비면 앞부분 버림)
    for i in range(len(out) - 1, 0, -1):
        if out[i]["year"] - out[i - 1]["year"] != 1:
            return out[i:]
    return out


def run_updates(fh: FinHistory, targets: list[tuple[str, str]], today: datetime, workers: int = 4,
                max_minutes: float = 20) -> int:
    """targets: [(code, corp)] 우선순위 순. 예산이 다하거나 max_minutes 가 지나거나 오류가 잇따르면 멈춘다.
    종목마다 바로 저장하므로 중간에 멈춰도 받은 만큼은 남는다. 반환: 처리한 종목 수."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    done = 0
    t0 = time.time()
    errs = {"n": 0}

    def one(t):
        code, corp = t
        if fh.budget.used >= fh.budget.n or time.time() - t0 > max_minutes * 60 or errs["n"] >= 30:
            return 0
        try:
            fh.update(code, corp, today)
            return 1
        except Exception as e:  # noqa: BLE001
            errs["n"] += 1
            log.warning("DART 재무 이력 %s: %s", code, e)
            if "한도" in str(e):
                fh.budget.used = fh.budget.n
            return 0

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for x in ex.map(one, targets):
            done += x
    log.info("DART 재무 이력: %d종목 갱신 · 호출 %d/%d · %.1f분 · 오류 %d", done, fh.budget.used, fh.budget.n,
             (time.time() - t0) / 60, errs["n"])
    return done
