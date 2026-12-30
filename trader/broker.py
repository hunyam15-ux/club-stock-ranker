"""키움증권 공식 패키지(kwcli, 키움증권 제공)로 조회·주문한다.

키(App Key·Secret)는 `kiwoomcli setup` 이 이 PC의 자격 증명 저장소에 넣어 두고, 이 프로그램은 읽거나 출력하지 않는다.
주문은 응답을 받지 못했을 때 다시 보내지 않는다(두 번 주문될 수 있어서).
"""
from __future__ import annotations

import time

from .plan import Holding, Quote, Stop

ACNT, ORDR, INFO = "/api/dostk/acnt", "/api/dostk/ordr", "/api/dostk/stkinfo"


class Rejected(Exception):
    """키움이 주문을 거절함(메시지 포함)"""


class Unknown(Exception):
    """주문이 들어갔는지 알 수 없음 — 사람이 확인해야 한다"""


def num(v, sign: bool = False) -> float:
    """'000000070000' · '-70000' · '+1.25' → 숫자. 시세의 부호는 전일 대비 방향일 뿐이라 기본은 떼어 낸다."""
    s = str(v or "").replace(",", "").strip()
    try:
        x = float(s)
    except ValueError:
        return 0.0
    return x if sign else abs(x)


def explain(e: Exception) -> str:
    """키움 오류 → 초보자용 안내"""
    n, m = type(e).__name__, str(e)
    hint = {
        "ModeNotConfiguredError": "키움 키가 아직 등록되지 않았습니다. 3-login 을 먼저 실행하세요.",
        "CredentialsNotFoundError": "키움 키를 찾을 수 없습니다. 3-login 을 다시 실행하세요.",
        "DeviceAuthenticationError": "이 PC의 인터넷 주소(IP)가 키움에 등록돼 있지 않습니다. 키움 REST API 사이트의 IP 등록에서 확인하세요(집 인터넷은 주소가 가끔 바뀝니다).",
        "ModeMismatchError": "모의투자 키와 실전 키가 섞였습니다. 두 키는 서로 다릅니다. 3-login 에서 다시 고르세요.",
        "InvalidCredentialsError": "App Key 나 Secret 이 틀렸습니다. 3-login 에서 다시 입력하세요.",
        "RateLimitError": "키움 호출 제한에 걸렸습니다. 1분 뒤 다시 실행하세요.",
        "DemoUnsupportedError": "모의투자에서는 되지 않는 기능입니다.",
    }.get(n)
    return f"{hint} ({m})" if hint else m


class Kiwoom:
    def __init__(self, mode: str, client=None, pause: float = 0.35):
        if client is None:
            try:
                from kiwoom import get_client
            except ImportError:
                raise Stop("키움 공식 패키지(kwcli)가 없습니다. 1-install 을 먼저 실행하세요.") from None
            try:
                client = get_client()                      # kiwoomcli setup 에서 고른 계좌
            except Exception as e:  # noqa: BLE001
                raise Stop(explain(e)) from e
        got = getattr(getattr(client, "auth", None), "mode", mode)
        if got != mode:
            word = {"demo": "모의투자", "real": "실전투자"}
            raise Stop(f"설정은 {word[mode]}인데 등록된 계좌는 {word.get(got, got)}입니다. settings.toml 의 mode 나 3-login 의 계좌를 맞추세요.")
        self.c, self.mode, self.pause, self._last = client, mode, pause, {}

    # ---- 공통
    def _wait(self, api_id: str) -> None:
        """같은 조회는 1초에 한 번, 다른 조회는 pause 초 간격"""
        now = time.monotonic()
        t = max(self._last.get(api_id, 0) + 1.05, max(self._last.values(), default=0) + self.pause)
        if t > now:
            time.sleep(t - now)
        self._last[api_id] = time.monotonic()

    def _read(self, api_id: str, path: str, body: dict, key: str | None = None):
        """조회(여러 번 불러도 안전). key 를 주면 이어지는 쪽까지 모은 목록."""
        rows, cont, nxt = [], None, None
        for _page in range(30):
            for k in range(4):
                self._wait(api_id)
                try:
                    r = self.c.fetch_page(api_id=api_id, path=path, body=body, cont_yn=cont, next_key=nxt)
                    break
                except Exception as e:  # noqa: BLE001
                    if type(e).__name__ == "RateLimitError" and k < 3:
                        time.sleep(2 * (k + 1))
                        continue
                    raise Stop(explain(e)) from e
            if key is None:
                return r.body
            rows += r.body.get(key) or []
            if not r.continuation.has_next:
                break
            cont, nxt = "Y", r.continuation.next_key
        return rows

    # ---- 조회
    def cash(self) -> float:
        """미수 없이 살 수 있는 현금: 주문가능금액·D+2 추정예수금·증거금 100% 주문가능금액(값이 있을 때) 중 가장 작은 값"""
        b = self._read("kt00001", ACNT, {"qry_tp": "3"})
        got = {k: num(b[k], True) for k in ("ord_alow_amt", "d2_entra", "100stk_ord_alow_amt") if str(b.get(k) or "").strip()}
        if "ord_alow_amt" not in got:
            return 0.0
        if got.get("100stk_ord_alow_amt") == 0 and got["ord_alow_amt"] > 0:      # 채워 주지 않는 계좌가 있을 수 있어 0 이면 보지 않는다
            got.pop("100stk_ord_alow_amt")
        return max(0.0, min(got.values()))

    def account(self) -> tuple[float, list[Holding]]:
        """(추정예탁자산, 보유 종목)"""
        body = {"qry_tp": "1", "dmst_stex_tp": "KRX"}
        total = num(self._read("kt00018", ACNT, body).get("prsm_dpst_aset_amt"))
        out = []
        for r in self._read("kt00018", ACNT, body, "acnt_evlt_remn_indv_tot"):
            code = str(r.get("stk_cd") or "").strip()
            code = code[1:] if len(code) == 7 else code          # 'A005930' → '005930'
            q = int(num(r.get("rmnd_qty")))
            if q:
                out.append(Holding(code, str(r.get("stk_nm") or "").strip(), q, int(num(r.get("trde_able_qty"))), num(r.get("cur_prc")), num(r.get("pur_pric"))))
        return total, out

    def quotes(self, codes: list[str]) -> dict[str, Quote]:
        out = {}
        codes = list(dict.fromkeys(codes))
        for i in range(0, len(codes), 3):                    # 명세의 stk_cd 길이가 20자 = 세 종목까지
            for r in self._read("ka10095", INFO, {"stk_cd": "|".join(codes[i:i + 3])}, "atn_stk_infr"):
                c = str(r.get("stk_cd") or "").strip()[:6]
                out[c] = Quote(c, str(r.get("stk_nm") or "").strip(), num(r.get("cur_prc")), num(r.get("sel_1th_bid") or r.get("sel_bid")),
                               num(r.get("buy_1th_bid") or r.get("buy_bid")), str(r.get("dt") or ""))
        return out

    def open_orders(self) -> dict[str, dict]:
        """{주문번호: {code, left}} 아직 체결되지 않은 주문"""
        out = {}
        for r in self._read("ka10075", ACNT, {"all_stk_tp": "0", "trde_tp": "0", "stk_cd": "", "stex_tp": "1"}, "oso"):
            left = int(num(r.get("oso_qty")))
            if left:
                out[str(r.get("ord_no")).zfill(7)] = {"code": str(r.get("stk_cd") or "").strip().lstrip("A")[:6], "left": left}
        return out

    # ---- 주문
    def _write(self, api_id: str, body: dict) -> dict:
        self._wait(api_id)
        try:
            return self.c.fetch_page(api_id=api_id, path=ORDR, body=body).body
        except Exception as e:  # noqa: BLE001
            if hasattr(e, "return_code") or type(e).__name__ in ("InvalidCredentialsError", "CredentialsNotFoundError"):
                raise Rejected(explain(e)) from e                 # 키움이 '안 됨'이라고 답함
            raise Unknown(f"키움의 답을 받지 못했습니다({type(e).__name__}).") from e

    def order(self, side: str, code: str, qty: int, price: int) -> str:
        """지정가 주문 → 주문번호"""
        if side not in ("buy", "sell") or qty <= 0 or price <= 0:
            raise ValueError("잘못된 주문")
        b = self._write("kt10000" if side == "buy" else "kt10001",
                        {"dmst_stex_tp": "KRX", "stk_cd": code, "ord_qty": str(int(qty)), "ord_uv": str(int(price)), "trde_tp": "0", "cond_uv": ""})
        no = str(b.get("ord_no") or "").strip()
        if not no:
            raise Unknown("주문번호를 받지 못했습니다.")
        return no.zfill(7)

    def cancel(self, no: str, code: str) -> None:
        """남은 수량 전부 취소"""
        self._write("kt10003", {"dmst_stex_tp": "KRX", "orig_ord_no": no, "stk_cd": code, "cncl_qty": "0"})
