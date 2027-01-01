"""AI 리서치: 숫자 선별, 근거 검사, Claude 호출 처리, 전체 실행. 네트워크도 API 키도 쓰지 않는다."""
import json
from types import SimpleNamespace as NS

import anthropic
import pytest
import yaml

from research import check, facts, run, shortlist
from research.claude import Claude, Stop

# 시험에 쓰는 설정은 여기서 정한다. config/research.yaml 의 모델·한도·종목 수를 바꿔도 시험은 그대로여야 한다(시험이 깨지면 사이트 갱신이 멈춘다)
CFG = {"source": "https://site.test/data", "weekly": False, "model": "claude-opus-5-6",
       "effort": {"screen": "medium", "dossier": "medium", "review": "high", "decide": "high"},
       "limits": {"max_cost_usd": 10, "reserve_usd": 2, "deep_dive": 10, "min_dossiers": 4, "final_picks": 6, "searches": 6},
       "shortlist": {"min_mcap_eok": 10000, "per_lens": 5, "per_sector_lens": 2, "per_sector": 3, "per_market": 20},
       "conflict": {"maker": ["ANT"], "holders": ["GOOGL"]},
       "price_usd": {"input": 4, "cache_write": 5, "cache_read": 0.2, "output": 20, "search": 0.01}}


def test_settings_file_has_every_value():
    real = yaml.safe_load((run.ROOT / "config" / "research.yaml").read_text(encoding="utf-8"))
    for k, v in CFG.items():
        assert k in real and (not isinstance(v, dict) or set(v) <= set(real[k])), k


# ------------------------------------------------------------------ 가짜 사이트 자료
def kr(code, name="한국회사", sector="기계", *, pick=None, **kw):
    return {"code": code, "name": name, "market": "코스피", "sector": sector, "price": 10000.0, "mcap_eok": 50000.0, "per": 10.0, "pbr": 1.0,
            "fwd_per": 8.0, "roe": 12.0, "div_yield": 2.0, "fscore": [6, 8], "gate": None, "group": None, "summary": ["기계를 만든다."],
            "alpha": {"q_op_yoy": 30.0, "last_q": "2026.09", "revision": 1.5, "orders": 0, "orders_pct": 0, "surprise": None, "surprise_q": None},
            "pick": {"score": 60, "quality": 60, "value": 60, "growth": 75, "trend": 60, "low_vol": 50, **(pick or {})},
            "thesis": {"ideas": [], "risks": ["변동성 높음"], "target_basis": ["현재 Forward PER 8.0배 (2026E)"]},
            "ret_1m": 1.0, "ret_3m": 5.0, "ret_6m": 9.0, "ret_12m": 20.0, "vol_annual": 40.0, "range_pos": 0.5, **kw}


def us(code, name="미국회사", sector="산업재", *, pick=None, **kw):
    return {"code": code, "name": name, "eng": "US Co", "exchange": "NYSE", "sector": sector, "industry": "기계", "summary": "기계", "price": 100.0,
            "price_time": "2026-12-31T16:00:00", "mcap_usd": 1e11, "per": 20.0, "pbr": 5.0, "fwd_per": 15.0, "roe": 20.0, "margin": 25.0,
            "q_rev_g": 0.39, "q_g": 0.5, "fwd_rev_g": 0.2, "fwd_eps_g": 0.25, "rev90": 0.03, "n_est": 20, "fcfy": 0.04, "debt_ratio": 50.0,
            "consensus": 120.0, "cons_date": "2026-12-24", "loss": False, "pre_gate": None, "fscore": [6, 8],
            "pick": {"score": 60, "quality": 60, "value": 60, "growth": 75, "trend": 60, "low_vol": 50, **(pick or {})}, "thesis": {"risks": []},
            "ret_1m": 1.0, "ret_3m": 5.0, "ret_6m": 9.0, "ret_12m": 20.0, "vol_annual": 30.0, **kw}


@pytest.fixture
def site(tmp_path):
    d = tmp_path / "data"
    (d / "stock").mkdir(parents=True)
    (d / "us").mkdir()
    rows = [[f"2026-{i:03d}", 5000 + i] for i in range(200)]
    latest = {"meta": {"generated_at": "2027-01-01 10:58 KST", "price_as_of": "2026-12-30",
                       "index_series": {"KOSPI": {"rows": rows}, "SPX": {"rows": rows}},
                       "macro": {"us10y": {"label": "미국 10년물 금리", "value": 5.06, "date": "2026-12-30", "chg_3m": -0.23}}},
              "stocks": [kr(f"00000{i}", sector=f"업종{i}") for i in range(4)]}
    (d / "latest.json").write_text(json.dumps(latest, ensure_ascii=False), encoding="utf-8")
    (d / "us.json").write_text(json.dumps({"fx": {"usdkrw": 1333.0}, "stocks": [us(f"US{c}", sector=f"섹터{c}") for c in "ABCD"] + [us("TINY", extra=True)]}, ensure_ascii=False), encoding="utf-8")
    (d / "stock" / "000000.json").write_text(json.dumps({
        "price": 10000.0, "target_cons": 15000.0, "cons_date": "2026-12-30", "gap200": -28.0, "debt_ratio": 26.7, "debt_basis": "DART 2026 3분기보고서",
        "annual": {"2025": {"estimate": False, "revenue": 971467.0, "op_income": 472063.0, "net_income": 429193.0},
                   "2026": {"estimate": True, "revenue": 3639396.0, "op_income": 2845433.0}},
        "quarters": {"2026.09": {"estimate": False, "revenue": 8412.0}}}, ensure_ascii=False), encoding="utf-8")
    return d


# ------------------------------------------------------------------ 사실표·선별
def test_facts_have_names_units_and_no_blanks(site):
    src = facts.Source(site)
    stocks, ctx = facts.load(src)
    s = stocks["000000"]
    facts.add_detail(src, s)
    f = s["facts"]
    assert f["fper"] == {"label": "2026년 예상 이익 기준 PER", "text": "8.0배"}   # 연초에도 '올해'라고 쓰지 않는다
    assert f["fy2026e"]["text"] == "매출 363.9조원, 영업이익 284.5조원"
    assert f["q2609"]["text"] == "매출 8,412억원"
    assert f["target"]["text"] == "15,000원, 현재가 대비 +50%"
    assert "surprise" not in f and "orders" not in f      # 값이 없으면 줄도 없다
    assert stocks["USA"]["facts"]["sales_q"]["text"] == "+39%"
    assert ctx["bench"]["KR"]["value"] == 5199 and "미국 10년물" in ctx["market"].lines()


def test_forecast_profit_on_another_basis_is_left_out():
    """지주사는 실적 순이익이 지배주주 몫인데 전망은 자회사 몫까지 더한 값일 때가 있다. 같은 줄에 두면 몇 배로 뛴 것처럼 보인다."""
    def line(forecast_ni, forecast_eps):
        st = {"facts": facts.Facts()}
        facts.kr_detail(st, {"price": 157000.0, "annual": {
            "2025": {"estimate": False, "revenue": 712594.0, "net_income": 9627.0, "eps": 12187.0},
            "2026": {"estimate": True, "revenue": 858728.0, "net_income": forecast_ni, "eps": forecast_eps}}})
        return st["facts"]["fy2026e"]["text"]
    assert line(87922.0, 41090.0) == "매출 85.9조원"
    assert line(32460.0, 41090.0) == "매출 85.9조원, 순이익 3.2조원"


def test_shortlist_spreads_sectors_and_skips_losers():
    raw = [kr(f"1{i:05d}", sector="반도체", pick={"growth": 99 - i}) for i in range(10)]
    raw += [kr("200000", sector="은행", pick={"growth": 71}), kr("300000", sector="조선", fwd_per=-3.0, pick={"growth": 100}),
            kr("400000", sector="화학", gate="순손실", pick={"growth": 100}), kr("500000", sector="식품", mcap_eok=900.0, pick={"growth": 100})]
    rows, n = shortlist.build({s["code"]: facts.kr_stock(s, "2026-12-30") for s in raw}, CFG["shortlist"])
    codes = [s["code"] for s in rows]
    assert "200000" in codes                                            # 점수가 낮아도 다른 업종이면 자리가 있다
    assert sum(s["sector"] == "반도체" for s in rows) <= 3
    assert not {"300000", "400000", "500000"} & set(codes)              # 적자 예상, 재무 관문 탈락, 작은 회사
    assert n == {"kr": 14, "us": 0, "eligible": 11, "shortlist": len(rows)}


# ------------------------------------------------------------------ 근거 검사
@pytest.mark.parametrize("a, b", [
    ("매출이 34억 달러를 넘었습니다", "revenue of $3.4 billion"), ("3조 4,000억원", "3.4 trillion won"), ("39% 늘었습니다", "rose 38.7 percent"),
    ("주가는 $83.77", "closed at $83.77"), ("2.5배", "2.5x"), ("영업이익 1조2000억원", "영업이익 1조 2,000억원"),
    ("이익 38억 유로", "profit of €3.8bn"), ("571억원", "내수 57,126백만 원"), ("8,992억원", "영업이익 8천992억원"), ("44조1,000억원", "약 44조1천억원"),
    ("17억2100만 달러", "sales were $1.721B"), ("121억4000만~122억9000만 달러", "between $12.14 billion and $12.29 billion")])
def test_same_number_in_other_words(a, b):
    assert check.amounts(a) and not check.missing(a, check.amounts(b))


def test_numbers_that_differ_are_caught():
    assert check.missing("매출이 45% 늘어 50억 달러", check.amounts("up 39% to $3.4 billion")) == ["45%", "50억 달러"]
    assert check.amounts("2026년 3분기, HBM4 12단, 11월 18일") == []        # 단위 없는 숫자는 대조하지 않는다


class FakePages:
    def __init__(self, **texts):
        self.texts = texts

    def text(self, url):
        return self.texts.get(url.split("/")[-1])


def checker(**texts):
    f = facts.Facts()
    f.put("op_q", "분기 영업이익", 84.0, facts.sg)
    found = {"https://www.news.com/a": {"title": "A", "age": "2026-12-01"}, "https://news.com/b?utm_source=x": {"title": "B", "age": None}}
    return check.Checker(f, found, FakePages(**texts))


def test_claims_keep_only_real_sources():
    ck = checker(a="Revenue rose 39% to $3.4 billion")
    ok = ck.claim({"title": "t", "refs": ["https://news.com/a", "https://made-up.com/x"]}, "매출이 39% 늘어 34억 달러")
    assert ok["check"] == "page" and [w["url"] for w in ok["web"]] == ["https://www.news.com/a"]   # 지어낸 주소는 사라진다
    assert ck.claim({"refs": ["https://made-up.com/x"]}, "좋습니다") is None
    assert ck.claim({"refs": ["[op_q]"]}, "영업이익이 84% 늘었습니다")["check"] == "data"
    assert ck.claim({"refs": ["op_q"]}, "영업이익이 90% 늘었습니다") is None                          # 자료와 다른 숫자
    assert ck.claim({"refs": ["https://news.com/a"]}, "매출이 45% 늘었습니다")["check"] == "nofind"
    assert ck.claim({"refs": ["https://news.com/b"]}, "매출이 45% 늘었습니다")["check"] == "link"      # 페이지를 못 엶
    assert ck.claim({"refs": []}, "찾지 못했습니다", need_ref=False)["check"] is None
    assert [d["why"] for d in ck.dropped] == ["확인되는 근거가 없음", "자료에 없는 숫자: 90%"]


def test_page_text_reads_korean_pages_and_ignores_empty_ones():
    body = "<html><script>var a='99%'</script><table><tr><td>2026</td><td>39%</td></tr></table>" + "<p>매출 증가</p>" * 200
    text = check.page_text(body.encode("cp949"))
    assert "매출 증가" in text and "99%" not in text and not check.missing("39%", check.amounts(text))
    assert check.page_text(b"<html><body><div id=app></div></body></html>") is None


# ------------------------------------------------------------------ Claude 호출
def usage(**kw):
    return NS(**{"input_tokens": 1000, "output_tokens": 100, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "server_tool_use": None, **kw})


def msg(stop, text=None, pages=None, **kw):
    content = [NS(type="web_search_tool_result", content=[NS(url=u, title="제목", page_age=None) for u in pages])] if pages else []
    content += [NS(type="web_search_tool_result", content=NS(type="web_search_tool_result_error", error_code="unavailable"))]
    content += [NS(type="text", text=text)] if text else []
    return NS(**{"stop_reason": stop, "content": content, "usage": usage(), "model": "claude-opus-5-6", "container": None, **kw})


class FakeClient:
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []
        self.beta = NS(messages=NS(stream=self.stream))

    def stream(self, **kw):
        self.sent.append(kw)
        ans = self.answers.pop(0)
        if isinstance(ans, Exception):
            raise ans
        ctx = NS(get_final_message=lambda: ans)
        return type("S", (), {"__enter__": lambda _: ctx, "__exit__": lambda *a: False})()


def test_ask_resumes_paused_search_and_collects_pages():
    c = FakeClient(msg("pause_turn", pages=["https://a.com/1"], container=NS(id="box"), usage=usage(server_tool_use=NS(web_search_requests=3))),
                   msg("end_turn", '{"ok": 1}', pages=["https://b.com/2"]))
    api = Claude(CFG, c)
    ans, pages = api.ask("dossier", "s", "p", {}, searches=6, key="MU")
    assert ans == {"ok": 1} and set(pages) == {"https://a.com/1", "https://b.com/2"} and api.searches == 3
    first, second = c.sent
    assert first["model"] == "claude-opus-5-6" and first["fallbacks"] == "default" and first["tools"][0]["max_uses"] == 6
    assert len(first["messages"]) == 1 and second["container"] == "box"
    assert second["messages"][1]["role"] == "assistant" and len(second["messages"]) == 2
    assert api.spent == pytest.approx(2 * (1000 * 4 + 100 * 20) / 1e6 + 0.03)


def test_ask_retries_broken_format_once_and_stops_on_refusal():
    api = Claude(CFG, FakeClient(msg("schema_enforcement_failed", '{"half'), msg("end_turn", '{"ok": 1}')))
    assert api.ask("screen", "s", "p", {})[0] == {"ok": 1}
    for bad in ([msg("refusal")], [msg("max_tokens", '{"half')], [msg("schema_enforcement_failed")] * 2, [msg("end_turn", "글")]):
        with pytest.raises(Stop):
            Claude(CFG, FakeClient(*bad)).ask("screen", "s", "p", {})


def broken(code=0):
    """SDK 가 내는 오류: 숫자를 주면 그 상태 코드의 응답, 안 주면 연결 끊김"""
    if not code:
        return anthropic.APIConnectionError(request=None)
    return anthropic.APIStatusError("오류", response=NS(status_code=code, request=None, headers={}), body=None)


def test_ask_waits_out_busy_servers_but_not_bad_keys(monkeypatch):
    waits = []
    monkeypatch.setattr("research.claude.time.sleep", waits.append)
    assert Claude(CFG, FakeClient(broken(), broken(529), msg("end_turn", '{"ok": 1}'))).ask("screen", "s", "p", {})[0] == {"ok": 1}
    assert waits == [30, 120]
    for answers, tries in (([broken(529)] * 3, 3), ([broken(401)], 1), ([broken(402)], 1)):       # 키나 잔액 문제는 기다려도 그대로다
        c = FakeClient(*answers)
        with pytest.raises(anthropic.APIError):
            Claude(CFG, c).ask("screen", "s", "p", {})
        assert len(c.sent) == tries


# ------------------------------------------------------------------ 전체 실행
def dossier(refs, n="39%"):
    c = {"title": f"매출이 {n} 늘었습니다", "text": "새 공장이 돌기 시작했습니다.", "refs": refs}
    return {"business": "기계를 만듭니다.", "conclusion": f"매출 {n} 증가가 이어지는지가 중요합니다.", "bull": [c, {**c, "refs": ["https://made-up.com"]}], "bear": [c],
            "valuation": {"text": "이미 기대가 들어 있습니다.", "refs": refs}, "catalysts": [{"when": "2027-01-28", "what": "실적 발표", "refs": refs}],
            "breakers": ["매출 증가율이 20% 아래로 떨어짐"], "answers": [{"q": "왜?", "a": "찾지 못했습니다.", "refs": []}], "unknown": ["고객 이름"], "stance": "buy"}


class Script:
    """단계 이름으로 답을 돌려주는 가짜 Claude"""
    via, models = "시험", {"claude-opus-5-6"}

    def __init__(self, picks=("USA", "없는종목", "USA", "000000"), cost=0.0, fail=()):
        self.picks, self.cost, self.spent, self.searches, self.prompts, self.fail = picks, cost, 0.0, 0, {}, fail

    def ask(self, stage, system, prompt, schema, searches=0, key=""):
        self.spent += self.cost
        self.prompts[stage + key] = prompt
        if key in self.fail:
            raise broken(529)
        if stage == "screen":
            return {"selected": [{"code": c, "why": "이유", "questions": ["왜?"]} for c in ("USA", "없는종목", "USB", "000000", "000001", "USD")],
                    "passed": [{"code": "USC", "why": "비쌈"}]}, {}
        if stage == "dossier":
            return (dossier(["sales_q"]), {}) if key.startswith("US") else (dossier(["https://news.com/a"]), {"https://news.com/a": {"title": "기사", "age": None}})
        if stage == "review":
            return {"reviews": [{"code": c, "hole": "약함", "missed": "환율", "reliability": 3, "stance": "support", "condition": "x"} for c in ("USA", "없는종목")], "overlap": "없음"}, {}
        return {"headline": "결론", "market_read": "시장", "picks": [
            {"code": c, "one_line": "매출이 39% 늘었습니다", "why": "77% 싸집니다", "worry": "경쟁", "action": "split", "entry": "실적", "horizon": "6개월", "conviction": "mid",
             "refs": ["sales_q", "https://made-up.com"]} for c in self.picks],
            "dropped": [{"code": "USB", "why": "비쌈"}], "previous": [{"code": "USA", "verdict": "keep", "why": "그대로"}], "gaps": ["모름"]}, {}


@pytest.fixture
def no_web(monkeypatch):
    monkeypatch.setattr(check.Pages, "text", lambda self, url: None)


def go(monkeypatch, site, out, api, *args, **cfg):
    monkeypatch.setattr(run, "Claude", lambda _: api)
    monkeypatch.setattr(run.yaml, "safe_load", lambda _: {**CFG, **cfg})
    return run.main(["--src", str(site), "--out", str(out), *args])


def test_full_run_writes_edition_and_keeps_old_ones(monkeypatch, site, tmp_path, no_web):
    out = tmp_path / "research"
    assert go(monkeypatch, site, out, Script()) == 0
    idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
    eid = idx["editions"][0]["id"]
    ed = json.loads((out / f"{eid}.json").read_text(encoding="utf-8"))
    assert [p["code"] for p in ed["picks"]] == ["USA", "000000"]              # 없는 종목과 중복은 버린다
    assert ed["picks"][0]["unchecked"] == ["77%"] and ed["picks"][0]["web"] == []
    assert (ed["funnel"]["kr"], ed["funnel"]["us"], ed["funnel"]["deep"]) == (4, 4, 5)   # 초고위험형 때문에 받아 둔 작은 회사(TINY)는 세지 않는다
    d = ed["stocks"]["USA"]["dossier"]
    assert len(d["bull"]) == 1 and d["bull"][0]["check"] == "data" and ed["checks"]["dropped"][0]["code"] == "USA"
    assert ed["stocks"]["000000"]["dossier"]["bull"][0]["check"] == "link"
    assert {x["code"]: x["why"] for x in ed["dropped"]}["USB"] == "비쌈"
    assert idx["editions"][0]["picks"][0]["price"] == 100.0 and idx["editions"][0]["bench"]["US"]["value"] == 5199

    api, before = Script(), (out / f"{eid}.json").read_bytes()                # 같은 날 다시 돌려도 지난 회차는 그대로
    assert go(monkeypatch, site, out, api) == 0
    idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in idx["editions"]] == [f"{eid}-2", eid] and (out / f"{eid}.json").read_bytes() == before
    assert idx["editions"][0]["previous"] == [{"code": "USA", "verdict": "keep", "price": 100.0, "shares": 1e9}]
    assert "USA 미국회사" in api.prompts["decide"] and "매출 증가율이 20% 아래로" in api.prompts["decide"]   # 지난 추천을 다시 본다


def test_budget_stops_research_but_still_decides(monkeypatch, site, tmp_path, no_web):
    out = tmp_path / "research"
    assert go(monkeypatch, site, out, Script(cost=1.5)) == 0                   # 1차 1.5 + 조사 4번 = 7.5. 다섯 번째는 한도(10-2)를 넘는다
    ed = json.loads(next(p for p in out.glob("20*.json")).read_text(encoding="utf-8"))
    assert len(ed["stocks"]) == 4 and [x["code"] for x in ed["dropped"] if "비용 한도" in x["why"]] == ["USD"]
    assert go(monkeypatch, site, tmp_path / "r2", Script(cost=3)) == 4         # 조사한 종목이 너무 적으면 발표하지 않는다
    assert not (tmp_path / "r2").exists()


def test_one_broken_stock_does_not_waste_the_rest(monkeypatch, site, tmp_path, no_web):
    out, res = tmp_path / "r", tmp_path / "result.md"
    assert go(monkeypatch, site, out, Script(fail=("USB",))) == 0
    ed = json.loads(next(out.glob("20*.json")).read_text(encoding="utf-8"))
    assert "USB" not in ed["stocks"] and len(ed["stocks"]) == 4
    assert go(monkeypatch, site, out, Script(fail=("USB",)), "--codes", "USA,USB", f"--result={res}") == 0
    ed = json.loads((out / f"{ed['id']}-USA.json").read_text(encoding="utf-8"))
    assert [x["code"] for x in ed["dropped"]] == ["USB"] and "조사를 마치지 못했습니다" in res.read_text(encoding="utf-8")
    assert go(monkeypatch, site, out, Script(fail=("USA",)), "--codes", "USA,USB", f"--result={res}") == 5   # 첫 종목부터 안 되면 바로 멈춘다
    assert "Claude API 오류" in res.read_text(encoding="utf-8")


def test_theme_run_shows_every_eligible_stock(monkeypatch, site, tmp_path, no_web):
    api = Script()
    assert go(monkeypatch, site, tmp_path / "r", api, "--ask", "배당 위주") == 0
    assert "이번 요청: 배당 위주" in api.prompts["screen"] and "후보 8개" in api.prompts["screen"]


def test_claude_never_picks_its_own_maker(monkeypatch, site, tmp_path, no_web):
    d = json.loads((site / "us.json").read_text(encoding="utf-8"))
    d["stocks"] += [us("ANT", sector="소프트웨어"), us("GOOGL", sector="인터넷")]
    (site / "us.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    out, api = tmp_path / "r", Script(picks=("ANT", "USA"))
    assert go(monkeypatch, site, out, api, "--ask", "AI 회사 위주") == 0       # 주제 조사는 대상 전체를 보여 준다
    assert "GOOGL" in api.prompts["screen"] and "ANT " not in api.prompts["screen"]
    assert go(monkeypatch, site, out, Script(), "--codes", "ANT") == 4
    assert go(monkeypatch, site, out, Script(), "--codes", "GOOGL,USA") == 0
    eds = [json.loads(p.read_text(encoding="utf-8")) for p in out.glob("20*.json")]
    assert not any("ANT" in e["stocks"] or "ANT" in {p["code"] for p in e["picks"]} for e in eds)
    got = next(e for e in eds if e["kind"] == "stock")["stocks"]
    assert got["GOOGL"]["conflict"] and not got["USA"]["conflict"]            # 앤트로픽 주주 회사에는 안내가 붙는다


def test_single_stock_research(monkeypatch, site, tmp_path, no_web):
    out, api = tmp_path / "r", Script()
    assert go(monkeypatch, site, out, api, "--codes", "USA", "--ask", "가격이 꺾였나?") == 0
    e = json.loads((out / "index.json").read_text(encoding="utf-8"))["editions"][0]
    assert e["kind"] == "stock" and e["id"].endswith("-USA") and e["picks"] == [] and e["studied"][0]["name"] == "미국회사"
    assert "가격이 꺾였나?" in api.prompts["dossierUSA"]
    assert go(monkeypatch, site, out, Script(), "--codes", "ZZZZ") == 4          # 자료에 없는 종목은 조사하지 않는다

# ------------------------------------------------------------------ GitHub 에서 실행
def test_issue_text_becomes_a_request():
    assert run.from_issue("[조사] 000660 mu", "가격이 꺾였나?") == (["000660", "MU"], "가격이 꺾였나?")
    codes, ask = run.from_issue("[추천] 배당 위주", "")
    assert codes == [] and ask.strip() == "배당 위주"
    for bad in ("화면이 깨져요", "[조사] 하이닉스"):
        with pytest.raises(Stop):
            run.from_issue(bad, "")


def test_issue_run_answers_with_a_link_or_the_reason(monkeypatch, site, tmp_path, no_web):
    out, res, api = tmp_path / "r", tmp_path / "result.md", Script()
    assert go(monkeypatch, site, out, api, "--title=[조사] usa", "--ask=가격이\n꺾였나?", f"--result={res}") == 0
    assert "/#/ai/" in res.read_text(encoding="utf-8") and "-USA\n" in res.read_text(encoding="utf-8")
    assert "가격이 꺾였나?" in api.prompts["dossierUSA"]
    for title, why in (("[조사] ZZZZ", "자료에 없는 종목"), ("[조사] USA USB USC USD", "3종목까지")):
        assert go(monkeypatch, site, out, Script(), f"--title={title}", f"--result={res}") == 4
        assert why in res.read_text(encoding="utf-8")


@pytest.mark.parametrize("weekly, key, made", [(True, "", False), (False, "있음", False), (True, "있음", True)])
def test_weekly_run_needs_the_switch_and_a_key(monkeypatch, site, tmp_path, no_web, weekly, key, made):
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    assert go(monkeypatch, site, tmp_path / "r", Script(), "--weekly", weekly=weekly) == 0
    assert (tmp_path / "r").exists() is made
