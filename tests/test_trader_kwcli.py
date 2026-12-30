"""공식 패키지(kwcli)를 그대로 쓰고, 상대만 이 PC 안의 가짜 키움 서버로 바꿔 끝에서 끝까지 돌려 본다.
가짜 서버는 공식 명세(패키지에 든 kiwoom_api_spec.json)의 필수 항목·이름과 맞지 않는 요청을 거절한다.
kwcli 는 파이썬 3.13 이상이 필요해, 없으면 건너뛴다."""
import json
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

import pytest

pytest.importorskip("kiwoom")
from trader import app  # noqa: E402
from trader import plan as P  # noqa: E402
from trader.broker import Kiwoom, Rejected  # noqa: E402

SPEC = {v["meta"]["API ID"]: v for v in json.loads((resources.files("kiwoom") / "_data" / "kiwoom_api_spec.json").read_text(encoding="utf-8"))["apis"].values()}
PX = {"005930": ("삼성전자", 70000), "011200": ("HMM", 20000), "069500": ("KODEX 200", 60000), "000660": ("SK하이닉스", 200000)}


class Server:
    def __init__(self):
        self.cash, self.h, self.log, self.reject, self.n = 10_000_000, {"000660": 2}, [], None, 0
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = me.answer(self.path, self.headers, body)
                raw = json.dumps(out, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json;charset=UTF-8")
                self.send_header("cont-yn", "N")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def answer(self, path, headers, b):
        ok = {"return_code": 0, "return_msg": "정상"}
        if path == "/oauth2/token":
            assert b["grant_type"] == "client_credentials" and b["appkey"] == "test-key" and b["secretkey"] == "test-secret"
            return {**ok, "token": "T", "token_type": "bearer", "expires_dt": (datetime.now(P.KST) + timedelta(hours=20)).strftime("%Y%m%d%H%M%S")}
        api = headers["api-id"]
        assert headers["authorization"] == "Bearer T", headers["authorization"]
        sp = SPEC[api]
        assert path == sp["meta"]["URL"], (api, path)
        fields = {f["element"]: f for f in sp["request"]["body"]}
        assert set(b) <= set(fields), (api, set(b) - set(fields))                              # 명세에 없는 항목을 보내지 않는다
        for k, f in fields.items():
            if f["required"] == "Y":
                assert str(b.get(k) or "") != "" and len(str(b[k])) <= int(f["length"]), (api, k, b.get(k))
        self.log.append((api, b))
        z = lambda v, n=15: f"{int(v):0{n}d}"  # noqa: E731
        if api == "kt00001":
            return {**ok, "entr": z(self.cash), "ord_alow_amt": z(self.cash), "100stk_ord_alow_amt": z(self.cash), "d2_entra": z(self.cash)}
        if api == "kt00018":
            tot = self.cash + sum(q * PX[c][1] for c, q in self.h.items())
            return {**ok, "prsm_dpst_aset_amt": z(tot), "acnt_evlt_remn_indv_tot": [
                {"stk_cd": "A" + c, "stk_nm": PX[c][0], "rmnd_qty": z(q), "trde_able_qty": z(q), "cur_prc": z(PX[c][1], 12), "pur_pric": z(PX[c][1])} for c, q in self.h.items() if q]}
        if api == "ka10095":
            return {**ok, "atn_stk_infr": [{"stk_cd": c, "stk_nm": PX[c][0], "cur_prc": f"-{PX[c][1]}", "sel_1th_bid": f"-{PX[c][1] + P.tick(PX[c][1])}", "buy_1th_bid": f"-{PX[c][1]}",
                                            "dt": "20270104"} for c in b["stk_cd"].split("|")]}
        if api == "ka10075":
            return {**ok, "oso": []}
        if api in ("kt10000", "kt10001"):
            if self.reject:
                return {"return_code": 20, "return_msg": self.reject}
            q, px, buy = int(b["ord_qty"]), int(b["ord_uv"]), api == "kt10000"
            assert b["trde_tp"] == "0" and b["dmst_stex_tp"] == "KRX"
            self.h[b["stk_cd"]] = self.h.get(b["stk_cd"], 0) + (q if buy else -q)
            self.cash += (-1 if buy else 1) * q * px
            self.n += 1
            return {**ok, "ord_no": f"{self.n:07d}", "dmst_stex_tp": "KRX"}
        raise AssertionError(api)


@pytest.fixture
def srv(monkeypatch, tmp_path):
    s = Server()
    for k, v in {"MOCK": s.url, "KIWOOM_MODE": "demo", "APP_KEY_MOCK": "test-key", "APP_SECRET_MOCK": "test-secret", "KIWOOM_TOKEN_STORE": "memory",
                 "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path), "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}.items():
        monkeypatch.setenv(k, v)
    yield s
    s.srv.shutdown()


def test_whole_day_against_official_client(srv, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "stopped", lambda: False)
    bk, book = Kiwoom("demo", pause=0), app.Book("demo", tmp_path)
    monkeypatch.setattr(bk, "_wait", lambda api: None)
    pf = {"generated_at": "2026-12-31 16:55 KST", "stocks": [{"code": "005930", "name": "삼성전자", "weight_pct": 40, "price": 70000}, {"code": "011200", "name": "HMM", "weight_pct": 40, "price": 20000}]}
    cfg = {**app.load_cfg(), "budget": 10_000_000}
    book.s["own"] = {"000660": 2}
    now = datetime(2027, 1, 4, 9, 30, tzinfo=P.KST)
    assert app.once(bk, book, cfg, pf, now, sleep=lambda s: None) == "ordered"
    sent = [(a, b["stk_cd"], int(b["ord_qty"]), int(b["ord_uv"])) for a, b in srv.log if a.startswith("kt1000")]
    assert sent == [("kt10001", "000660", 2, 200000), ("kt10000", "005930", 57, 70100), ("kt10000", "011200", 199, 20050)]
    assert book.s["own"] == {"005930": 57, "011200": 199} and srv.cash > 2_000_000


def test_refusal_and_wrong_account(srv, tmp_path):
    bk = Kiwoom("demo", pause=0)
    srv.reject = "모의투자 장종료 상태입니다"
    with pytest.raises(Rejected, match="장종료"):
        bk.order("buy", "005930", 1, 70000)
    with pytest.raises(P.Stop, match="맞추세요"):
        Kiwoom("real")                                   # 설정은 실전인데 등록된 키는 모의 → 멈춤


def test_cash_is_the_safest_number(monkeypatch):
    bk = Kiwoom.__new__(Kiwoom)
    for body, want in (({"ord_alow_amt": "000000005000000", "d2_entra": "000000003000000", "100stk_ord_alow_amt": "000000004000000"}, 3_000_000),
                       ({"ord_alow_amt": "000000005000000", "d2_entra": "000000005000000", "100stk_ord_alow_amt": "000000000000000"}, 5_000_000),
                       ({"ord_alow_amt": "000000005000000", "d2_entra": "-00000001000000"}, 0), ({"d2_entra": "000000005000000"}, 0)):
        monkeypatch.setattr(bk, "_read", lambda *a, b=body: b, raising=False)
        assert bk.cash() == want
