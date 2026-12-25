"""KRX Open API (data-dbg.krx.co.kr) — 일별 매매정보·종목 기본정보.

엔드포인트와 인증 방식(AUTH_KEY 헤더)은 korea-stock-mcp (jjlabsio, ISC License, Copyright (c) 2025 jjlabsio)의
src/krx/get-trade-info.ts · get-base-info.ts 를 파이썬으로 옮긴 것이다.
키는 환경변수 KRX_API_KEY 로만 받는다(GitHub Secrets). 없으면 enabled=False 로 조용히 비켜 선다.

쓰임
- 백테스트: 월말마다 그날 상장돼 있던 '전 종목'의 종가·시가총액 → 나중에 상장폐지된 종목도 들어가 생존편향이 없다.
- 일일 수집: 공식 종가·상장주식수 교차 확인.
"""
from __future__ import annotations

import os

from .util import get, log, to_num

URL = {
    ("trade", "KOSPI"): "http://data-dbg.krx.co.kr/svc/apis/sto/stk_bydd_trd",
    ("trade", "KOSDAQ"): "http://data-dbg.krx.co.kr/svc/apis/sto/ksq_bydd_trd",
    ("base", "KOSPI"): "http://data-dbg.krx.co.kr/svc/apis/sto/stk_isu_base_info",
    ("base", "KOSDAQ"): "http://data-dbg.krx.co.kr/svc/apis/sto/ksq_isu_base_info",
}


class KRX:
    def __init__(self, sess, key: str | None = None):
        self.sess = sess
        self.key = (key or os.environ.get("KRX_API_KEY", "")).strip()

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def _call(self, kind: str, market: str, bas_dd: str) -> list[dict]:
        r = get(self.sess, URL[(kind, market)], params={"basDd": bas_dd},
                headers={"AUTH_KEY": self.key, "Content-Type": "application/json"}, sleep=0.2, timeout=40)
        js = r.json()
        rows = js.get("OutBlock_1")
        if rows is None:
            raise RuntimeError(f"KRX {kind} {market} {bas_dd}: {str(js)[:120]}")
        return rows

    def daily(self, bas_dd: str, markets=("KOSPI", "KOSDAQ")) -> list[dict]:
        """그날 상장 전 종목: code, name, market, close, chg_pct, mktcap(원), shares, value(거래대금)."""
        out = []
        for m in markets:
            for x in self._call("trade", m, bas_dd):
                close = to_num(x.get("TDD_CLSPRC"))
                if not close:
                    continue
                out.append({"code": str(x.get("ISU_CD") or "")[-6:], "name": x.get("ISU_NM"), "market": m,
                            "sect": x.get("SECT_TP_NM"), "close": close, "chg_pct": to_num(x.get("FLUC_RT")),
                            "mktcap": to_num(x.get("MKTCAP")), "shares": to_num(x.get("LIST_SHRS")),
                            "value": to_num(x.get("ACC_TRDVAL"))})
        return out

    def check(self) -> bool:
        try:
            from datetime import timedelta

            from .util import now_kst
            d = now_kst()
            for k in range(1, 8):
                dd = (d - timedelta(days=k)).strftime("%Y%m%d")
                if self._call("trade", "KOSPI", dd):
                    return True
        except Exception as e:  # noqa: BLE001
            log.warning("KRX Open API 확인 실패: %s", e)
        return False
