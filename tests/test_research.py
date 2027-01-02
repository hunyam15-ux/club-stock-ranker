"""AI 리서치: 조사할 순서, 근거 검사, 할 일과 답 주고받기, 전체 진행. 네트워크는 쓰지 않는다."""
import json
import os
import re
from types import SimpleNamespace as NS

import pytest
import yaml

from research import check, desk, facts, run

# 시험에 쓰는 설정은 여기서 정한다. config/research.yaml 의 종목 수 등을 바꿔도 시험은 그대로여야 한다(시험이 깨지면 사이트 갱신이 멈춘다)
CFG = {"source": "https://site.test/data",
       "limits": {"deep_dive": 5, "theme_list": 7, "min_dossiers": 4, "final_picks": 6, "searches": 6},
       "conflict": {"maker": ["ANT"], "holders": ["GOOGL"]}}


def test_settings_file_has_every_value():
    real = yaml.safe_load((run.ROOT / "config" / "research.yaml").read_text(encoding="utf-8"))
    for k, v in CFG.items():
        assert k in real and (not isinstance(v, dict) or set(v) <= set(real[k])), k


# ------------------------------------------------------------------ 가짜 사이트 자료
SCORE = {"USA": 80, "USB": 79, "000000": 78, "000001": 77, "USD": 76, "000002": 70, "USC": 69, "000003": 68, "TINY": 99}      # 위의 다섯 종목을 조사한다


def kr(code, name="한국회사", sector="기계", *, pick=None, **kw):
    return {"code": code, "name": name, "market": "코스피", "sector": sector, "price": 10000.0, "mcap_eok": 50000.0, "per": 10.0, "pbr": 1.0,
            "fwd_per": 8.0, "roe": 12.0, "div_yield": 2.0, "fscore": [6, 8], "gate": None, "group": None, "summary": ["기계를 만든다."],
            "alpha": {"q_op_yoy": 30.0, "last_q": "2026.09", "revision": 1.5, "orders": 0, "orders_pct": 0, "surprise": None, "surprise_q": None},
            "pick": {"score": SCORE.get(code, 60), "quality": 60, "value": 60, "growth": 75, "flow": 58, **(pick or {})},
            "thesis": {"ideas": [], "risks": ["변동성 높음"], "target_basis": ["현재 Forward PER 8.0배 (2026E)"]},
            "ret_1m": 1.0, "ret_3m": 5.0, "ret_6m": 9.0, "ret_12m": 20.0, "vol_annual": 40.0, "range_pos": 0.5, **kw}


def us(code, name="미국회사", sector="산업재", *, pick=None, **kw):
    return {"code": code, "name": name, "eng": "US Co", "exchange": "NYSE", "sector": sector, "industry": "기계", "summary": "기계", "price": 100.0,
            "price_time": "2026-12-31T16:00:00", "mcap_usd": 1e11, "per": 20.0, "pbr": 5.0, "fwd_per": 15.0, "roe": 20.0, "margin": 25.0,
            "q_rev_g": 0.39, "q_g": 0.5, "fwd_rev_g": 0.2, "fwd_eps_g": 0.25, "rev90": 0.03, "n_est": 20, "fcfy": 0.04, "debt_ratio": 50.0,
            "consensus": 120.0, "cons_date": "2026-12-24", "loss": False, "pre_gate": None, "fscore": [6, 8],
            "pick": {"score": SCORE.get(code, 60), "quality": 60, "value": 60, "growth": 75, "flow": 58, **(pick or {})}, "thesis": {"risks": []},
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


# ------------------------------------------------------------------ 사실표·조사할 순서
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


def test_research_follows_the_score_order(site):
    """2027-01-01 사용자 결정: 아무거나 골라 조사하지 않고 점수 순서대로 조사한다. 업종이 몰리거나 작은 회사이거나 적자여도 건너뛰지 않는다"""
    d = json.loads((site / "latest.json").read_text(encoding="utf-8"))
    d["stocks"] += [kr("100000", mcap_eok=3000.0, fwd_per=-3.0, sector="업종1", pick={"score": 90}), kr("200000", group="한그룹", pick={"score": 88}), kr("300000", group="한그룹", pick={"score": 87})]
    (site / "latest.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    stocks = facts.load(facts.Source(site))[0]
    assert [s["code"] for s in run.in_order(stocks)][:5] == ["100000", "200000", "USA", "USB", "000000"]           # 같은 그룹은 점수가 높은 하나만
    assert [stocks[c]["rank"] for c in ("100000", "200000", "300000", "USA")] == [1, 2, 3, 4] and "TINY" not in stocks      # 순위는 화면의 점수표와 같다
    assert [s["code"] for s in run.in_order(stocks, one_per_group=False)][2] == "300000"
    top, again = run.up_next(stocks, [{"code": "USA"}, {"code": "USC"}, {"code": "GONE"}], 3)
    assert [s["code"] for s in top] == ["100000", "200000", "USA"] and [s["code"] for s in again] == ["USC"]        # 점수가 내려간 지난 추천은 더 조사한다
    stocks["100000"]["pick"]["ai"] = {"score": 90}                                                                  # 이미 조사한 종목은 건너뛰고 다음 차례로
    assert [s["code"] for s in run.up_next(stocks, [], 2)[0]] == ["200000", "USA"]


def test_score_line_matches_the_table(site):
    s = facts.load(facts.Source(site))[0]["USA"]
    s["pick"]["minus"] = [{"k": "trend", "pts": 4.5, "note": "200일 평균보다 4.5% 낮음"}]
    assert run.score(s) == "1위 80점 (기본점수 80점: 퀄리티 60 · 가치 60 · 성장 75 · 주가 흐름 58 · 200일 평균보다 4.5% 낮음 −4.5점)" and run.score(s, False) == "1위 80점"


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


def test_notes_tell_what_to_fix():
    """지웠거나 확인하지 못한 것은 이유와 함께 조사한 Claude 에게 돌려준다"""
    ck = checker(a="Revenue rose 39%")
    ck.claim({"refs": ["op_qq", "https://made-up.com/x"]}, "좋습니다")
    ck.claim({"refs": ["https://news.com/a"]}, "매출이 45% 늘었습니다")
    ck.claim({"refs": ["https://news.com/b"]}, "매출이 45% 늘었습니다")
    said = "\n".join(ck.notes)
    for part in ("op_qq", "made-up.com", "지운 주장 — 확인되는 근거가 없음", "원문에서 못 찾은 숫자 — 45%", "페이지를 열지 못해 확인하지 못한 숫자 — 45%"):
        assert part in said, part


def test_page_that_does_not_exist_is_not_a_source():
    ck = checker(a="", b="Revenue rose 39%")                 # 빈 글자 = 404. 지어낸 주소는 대개 여기서 걸린다
    assert ck.claim({"refs": ["https://news.com/a"]}, "매출이 39% 늘었습니다") is None
    assert [w["url"] for w in ck.claim({"refs": ["https://news.com/a", "https://news.com/b"]}, "매출이 39% 늘었습니다")["web"]] == ["https://news.com/b?utm_source=x"]


class Reply:
    def __init__(self, code, body=b"", kind="text/html"):
        self.status_code, self.body, self.headers = code, body, {"content-type": kind}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def iter_content(self, n):
        yield self.body


def test_pages_are_read_once_and_kept(monkeypatch, tmp_path):
    seen, body = [], ("<p>" + "매출 증가 " * 300 + "</p>").encode()
    replies = {"https://a.com/ok": Reply(200, body), "https://a.com/gone": Reply(404), "https://a.com/shut": Reply(403), "https://a.com/file": Reply(200, body, "application/pdf")}

    class Sess(Reply):
        def __init__(self):
            pass

        def get(self, url, **kw):
            seen.append(url)
            return replies[url]
    monkeypatch.setattr(check, "session", Sess)
    p = check.Pages(tmp_path / "pages.json")
    p.load([*replies, "http://127.0.0.1/secret", "file:///c:/x"])
    assert "매출 증가" in p.text("https://a.com/ok") and p.text("https://a.com/gone") == ""
    assert p.text("https://a.com/shut") is p.text("https://a.com/file") is p.text("http://127.0.0.1/secret") is None
    assert sorted(seen) == sorted(replies)
    check.Pages(tmp_path / "pages.json").load(replies)       # 다시 검사할 때는 못 열었던 페이지만 연다
    assert sorted(seen[4:]) == ["https://a.com/file", "https://a.com/shut"]


# ------------------------------------------------------------------ 작업 폴더
def test_answer_must_have_the_asked_shape(tmp_path):
    d, good = desk.Desk(tmp_path), {"model": "claude-opus-5-6", "separate": True, "answer": {
        "reviews": [{"code": "MU", "hole": "약함", "missed": "환율", "reliability": 3, "stance": "support", "condition": "없음", "grades": {k: {"n": 3, "why": "보통"} for k in ("earn", "price", "risk", "plan")}}], "overlap": "없음"}}

    def bad(x, **kw):
        (tmp_path / "review.json").write_text(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False), encoding="utf-8-sig")    # PowerShell 처럼 BOM 을 붙여도 읽는다
        try:
            d.ask("review", "자료", **kw)
        except desk.Wait as w:
            return " ".join(w.todo[0][1]) or "없음"
    with pytest.raises(desk.Wait) as w:
        d.ask("review", "자료")
    assert w.value.todo == [("review", [])] and "자료" in (tmp_path / "review.md").read_text(encoding="utf-8")
    assert bad(good) is None and d.used["review"]["separate"] is True
    row = good["answer"]["reviews"][0]
    for broken, why in (({**good, "answer": {**good["answer"], "reviews": [{**row, "reliability": "3"}]}}, "answer.reviews[0].reliability: 1~5"),
                        ({**good, "answer": {**good["answer"], "reviews": [{**row, "stance": "yes"}]}}, "support | conditional | oppose"),
                        ({**good, "answer": {**good["answer"], "reviews": [{k: v for k, v in row.items() if k != "hole"}]}}, "answer.reviews[0].hole: 빠졌습니다"),
                        ({**good, "answer": {**good["answer"], "extra": 1}}, "answer.extra: 없는 항목"), ({**good, "answer": {**good["answer"], "overlap": " "}}, "answer.overlap: 글이 비었"),
                        ({**good, "separate": "yes"}, "separate:"), ({**good, "model": "Opus"}, "model:"), ({**good, "answer": {**good["answer"], "reviews": {}}}, "목록"), ("{", "JSON")):
        assert why in bad(broken), why
    assert bad(good, also=lambda a: ["빠진 종목: 000660"]) == "빠진 종목: 000660"


def test_source_pages_need_title_and_day():
    ok = {"https://a.com/x": {"title": "제목", "age": None}, "https://a.com/y": {"title": "제목", "age": "2026-12-01"}}
    assert desk.fit_pages(ok) == []
    assert len(desk.fit_pages({"a.com": ok["https://a.com/x"], "https://a.com/1": {"title": ""}, "https://a.com/2": {"title": "제목", "age": "3일 전"}})) == 3


def test_numbers_stay_the_same_while_researching(site, tmp_path):
    src = facts.Source(site, tmp_path / "keep")
    before = src.read("latest.json")
    (site / "latest.json").write_text("{}", encoding="utf-8")          # 조사하는 동안 사이트가 갱신됐다
    assert facts.Source(site, tmp_path / "keep").read("latest.json") == before


# ------------------------------------------------------------------ 전체 진행
def dossier(refs, n="39%"):
    c = {"title": f"매출이 {n} 늘었습니다", "text": "새 공장이 돌기 시작했습니다.", "refs": refs}
    return {"business": "기계를 만듭니다.", "conclusion": f"매출 {n} 증가가 이어지는지가 중요합니다.", "bull": [c, {**c, "refs": ["https://made-up.com"]}], "bear": [c],
            "valuation": {"text": "이미 기대가 들어 있습니다.", "refs": refs}, "catalysts": [{"when": "2027-01-28", "what": "실적 발표", "refs": refs}],
            "breakers": ["매출 증가율이 20% 아래로 떨어짐"], "answers": [{"q": "왜?", "a": "찾지 못했습니다.", "refs": []}], "unknown": ["고객 이름"], "stance": "buy"}


def answer(folder, name, picks):
    """할 일을 받은 Claude 가 적을 답"""
    stage, _, key = name.partition("-")
    done = sorted(p.stem[8:] for p in folder.glob("dossier-*.json") if "skip" not in json.loads(p.read_text(encoding="utf-8")))   # 리눅스는 파일 순서가 제멋대로다
    out = {"model": "claude-opus-5-6"}
    if stage == "questions":
        given = re.findall(r"^(\S+) .+ — \d+위 ", (folder / "questions.md").read_text(encoding="utf-8"), re.M)
        out["answer"] = {"stocks": [{"code": c, "why": "의심", "questions": ["왜?"]} for c in reversed(given)]}
    elif stage == "screen":
        sel = ("USA", "USB", "000000", "000001", "USD")
        out["answer"] = {"selected": [{"code": c, "why": "이유", "questions": ["왜?"]} for c in sel], "passed": [{"code": "000002", "why": "배당이 적음"}]}
    elif stage == "dossier":
        url = "https://news.com/a"
        out |= {"searches": 6, "pages": {} if key.startswith("US") else {url: {"title": "기사", "age": None}}, "answer": dossier(["sales_q"] if key.startswith("US") else [url])}
    elif stage == "review":
        out |= {"separate": True, "answer": {"overlap": "없음", "reviews": [
            {"code": c, "hole": "약함", "missed": "환율", "reliability": 3, "stance": "support", "condition": "x", "grades": {k: {"n": 3, "why": "보통"} for k in ("earn", "price", "risk", "plan")}} for c in done]}}
    elif stage == "grade":
        out |= {"separate": True, "answer": {"grades": [{"code": c, "grades": {k: {"n": 4 if k == "earn" else 3, "why": "좋음"} for k in ("earn", "price", "risk", "plan")}} for c in done]}}
    else:
        old = "지난 추천: 없음" not in (folder / "decide.md").read_text(encoding="utf-8")
        out["answer"] = {"headline": "결론", "market_read": "시장", "picks": [
            {"code": c, "one_line": "매출이 39% 늘었습니다", "why": "77% 싸집니다", "worry": "경쟁", "action": "split", "entry": "실적", "horizon": "6개월", "conviction": "mid",
             "refs": ["sales_q" if c.startswith("US") else "roe", "https://made-up.com"]} for c in picks],
            "dropped": [{"code": c, "why": "비쌈"} for c in done if c not in picks],
            "previous": [{"code": c, "verdict": "keep", "why": "그대로"} for c in picks] if old else [], "gaps": ["모름"]}
    return out


@pytest.fixture
def work(monkeypatch, site, tmp_path, capsys):
    """start 부터 save 까지 할 일이 나오는 대로 답을 적는다. tweak(이름, 답)으로 답을 바꿔 볼 수 있다"""
    monkeypatch.setattr(run.yaml, "safe_load", lambda _: CFG)
    monkeypatch.setattr(check.Pages, "_open", lambda self, url: None)
    common = ["--src", str(site), "--out", str(tmp_path / "research"), "--work", str(tmp_path / "work")]

    def go(*args, tweak=lambda name, d: d, picks=("USA", "000000"), save=True):
        had = set((tmp_path / "work").glob("*"))
        code, said = run.main(["start", *args, *common]), [capsys.readouterr().out]
        new = set((tmp_path / "work").glob("*")) - had
        folder = new.pop() if new else None
        while folder and not code and (todo := [p.stem for p in folder.glob("*.md") if not p.with_suffix(".json").exists()]):
            for name in todo:
                (folder / f"{name}.json").write_text(json.dumps(tweak(name, answer(folder, name, picks)), ensure_ascii=False), encoding="utf-8")
            code = run.main(["next", str(folder), *common])
            said.append(capsys.readouterr().out)
        if save and folder and not code:
            code = run.main(["save", str(folder), *common])
            said.append(capsys.readouterr().out)
        return NS(code=code, said=said, folder=folder, out=tmp_path / "research",
                  again=lambda step: (run.main([step, str(folder), *common]), capsys.readouterr().out))
    return go


def editions(out):
    idx = json.loads((out / "index.json").read_text(encoding="utf-8"))["editions"]
    return idx, json.loads((out / f"{idx[0]['id']}.json").read_text(encoding="utf-8"))


def test_full_run_writes_edition_and_keeps_old_ones(work):
    w = work()
    assert w.code == 0, w.said[-1]
    idx, ed = editions(w.out)
    assert [p["code"] for p in ed["picks"]] == ["USA", "000000"] and ed["made_by"] == {"models": ["claude-opus-5-6"], "searches": 30, "separate_review": True}
    assert ed["stocks"]["USA"]["review"]["grades"]["earn"] == {"n": 3.5, "each": [3, 4], "why": "보통 (다른 채점자는 4점: 좋음)"} and ed["stocks"]["USA"]["review"]["grades"]["risk"]["n"] == 3      # 두 사람이 매긴 점수의 평균
    assert ed["picks"][0]["unchecked"] == ["77%"] and ed["picks"][0]["web"] == [] and "77%" in w.said[-2]      # 저장하기 전에 알려 준다
    assert ed["funnel"] == {"kr": 4, "us": 4, "top": 5, "again": 0, "fresh": True, "deep": 5, "picks": 2}   # 초고위험형 때문에 받아 둔 작은 회사(TINY)는 세지 않는다
    assert [(c, s["rank"], s["score"]) for c, s in ed["stocks"].items()] == [("USA", 1, 80), ("USB", 2, 79), ("000000", 3, 78), ("000001", 4, 77), ("USD", 5, 76)]
    d = ed["stocks"]["USA"]["dossier"]
    assert len(d["bull"]) == 1 and d["bull"][0]["check"] == "data" and ed["checks"]["dropped"][0]["code"] == "USA"
    assert ed["stocks"]["000000"]["dossier"]["bull"][0]["check"] == "link"
    assert [x["code"] for x in ed["dropped"]] == ["USB", "000001", "USD"] and ed["passed"] == []      # 점수 순서로 정해져 있어 미리 넘기는 종목이 없다
    assert idx[0]["picks"][0]["price"] == 100.0 and idx[0]["bench"]["US"]["value"] == 5199

    first = w.out / f"{ed['id']}.json"
    before = first.read_bytes()
    w = work()                                                                # 같은 날 다시 뽑아도 지난 회차는 그대로
    idx, _ = editions(w.out)
    assert [e["id"] for e in idx] == [f"{ed['id']}-2", ed["id"]] and first.read_bytes() == before and b"\r" not in before
    assert idx[0]["previous"][0] == {"code": "USA", "verdict": "keep", "price": 100.0, "shares": 1e9}
    decide = (w.folder / "decide.md").read_text(encoding="utf-8")
    assert "USA 미국회사" in decide and "매출 증가율이 20% 아래로" in decide             # 지난 추천을 다시 본다


def test_wrong_codes_are_sent_back_before_anything_is_published(work):
    def tweak(name, d):
        if name == "decide":
            d["answer"]["picks"].append({**d["answer"]["picks"][0], "code": "USC"})     # 조사하지 않은 종목
            d["answer"]["dropped"].pop()
        return d
    w = work(tweak=tweak, save=False)
    assert "decide.json 고치기" in w.said[-1] and "여기에 올 수 없는 종목: USC" in w.said[-1] and "빠진 종목: USD" in w.said[-1]
    code, said = w.again("save")
    assert code == 1 and "고치기" in said and not w.out.exists()


def test_every_given_stock_needs_questions(work):
    """조사할 종목은 점수가 정한다: Claude 가 마음대로 빼거나 바꾸지 못한다"""
    def tweak(name, d):
        if name == "questions":
            d["answer"]["stocks"][0]["code"] = "000003"
        return d
    w = work(tweak=tweak, save=False)
    assert "questions.json 고치기" in w.said[-1] and "빠진 종목: USD" in w.said[-1] and "여기에 올 수 없는 종목: 000003" in w.said[-1]


def test_last_picks_stay_only_when_picked_again(site, work):
    assert work().code == 0
    d = json.loads((site / "us.json").read_text(encoding="utf-8"))
    d["stocks"][0] = us("USA", sector="섹터A", pick={"score": 10})                          # 이제 점수로는 조사할 차례가 오지 않는다
    (site / "us.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    w = work()
    ed = editions(w.out)[1]
    assert w.code == 0 and (ed["funnel"]["top"], ed["funnel"]["again"]) == (5, 1) and ed["stocks"]["USA"]["rank"] == 8
    assert ed["picks"][0]["code"] == ed["previous"][0]["code"] == "USA"                      # 그래도 다시 조사해서 다시 골랐다
    assert "지난 추천 1종목" in (w.folder / "questions.md").read_text(encoding="utf-8")

    def tweak(name, d):
        if name == "decide":
            a = d["answer"]
            a["dropped"].append({"code": a["picks"].pop(0)["code"], "why": "비쌈"})      # USA 를 빼 놓고 '유지'라고 적었다
            a["previous"][1]["verdict"] = "drop"                                        # 000000 은 다시 고르고 '뺌'이라고 적었다
        return d
    w = work(tweak=tweak, save=False)
    assert "USA: 이번 picks 에 없으니 drop" in w.said[-1] and "000000: 이번 picks 에 있으니 keep" in w.said[-1]


def test_review_must_be_newer_than_the_dossiers(work):
    w = work(save=False)
    file, later = w.folder / "dossier-USA.json", (w.folder / "decide.json").stat().st_mtime + 60
    os.utime(file, (later, later))
    assert "review.json 고치기" in w.again("next")[1]
    os.utime(w.folder / "review.json", (later + 1, later + 1))
    assert "grade.json 고치기" in w.again("next")[1]
    os.utime(w.folder / "grade.json", (later + 1, later + 1))
    assert "decide.json 고치기" in w.again("save")[1] and not w.out.exists()


def test_skipped_stock_is_told_and_too_few_is_not_published(work):
    def skip(*codes):
        return lambda name, d: {"skip": "자료를 찾지 못했습니다."} if name[8:] in codes and name.startswith("dossier") else d
    w = work(tweak=skip("USB"))
    ed = editions(w.out)[1]
    assert w.code == 0 and "USB" not in ed["stocks"] and {x["code"]: x["why"] for x in ed["dropped"]}["USB"] == "자료를 찾지 못했습니다."
    w = work(tweak=skip("USB", "USD"))
    assert w.code == 1 and "발표하지 않습니다" in w.said[-1]


def test_same_research_is_saved_once_and_with_fresh_numbers(work):
    w = work("--codes", "USA")
    assert w.code == 0 and w.again("save")[0] == 1 and len(editions(w.out)[0]) == 1
    w = work("--codes", "USB", save=False)
    data = w.folder / "data" / "latest.json"
    os.utime(data, (data.stat().st_mtime - 90000,) * 2)
    code, said = w.again("save")
    assert code == 1 and "하루가 지났습니다" in said and len(editions(w.out)[0]) == 1


def test_theme_run_lists_stocks_in_score_order(work):
    work()
    w = work("--ask", "배당 위주")
    screen, ed = (w.folder / "screen.md").read_text(encoding="utf-8"), editions(w.out)[1]
    assert w.code == 0 and "이번 요청: 배당 위주" in screen and "점수 순서로 7종목" in screen and editions(w.out)[0][0]["ask"] == "배당 위주"
    at = [screen.index(f"\n{c} ") for c in sorted(SCORE, key=SCORE.get, reverse=True) if c not in ("TINY", "000003")]
    assert at == sorted(at) and "\n000003 " not in screen                # 점수 순서로 적고, 정한 수까지만 보여 준다
    assert ed["funnel"]["listed"] == 7 and [x["code"] for x in ed["passed"]] == ["000002"]
    assert ed["previous"] == []          # 기본형에 쓰지 않는 추천이라, 지난 추천을 유지한다거나 뺀다고 말하지 않는다


def test_claude_never_picks_its_own_maker(site, work):
    d = json.loads((site / "us.json").read_text(encoding="utf-8"))
    d["stocks"] += [us("ANT", "앤트로픽", "소프트웨어", pick={"score": 99}), us("GOOGL", "알파벳", "인터넷", pick={"score": 98})]
    (site / "us.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    for args, name in ((("--ask", "AI 회사 위주"), "screen"), ((), "questions")):      # 점수가 가장 높아도 조사할 차례에 넣지 않는다
        text = (work(*args, save=False).folder / f"{name}.md").read_text(encoding="utf-8")
        assert "\nGOOGL " in text and "ANT " not in text and "앤트로픽" not in text
    for name in ("ANT", "앤트로픽"):
        w = work("--codes", name)
        assert w.code == 1 and "조사하지 않습니다" in w.said[0] and w.folder is None     # 시작하지 못하면 작업 폴더도 남기지 않는다
    w = work("--codes", "GOOGL,USA")
    got = editions(w.out)[1]["stocks"]
    assert got["GOOGL"]["conflict"] and not got["USA"]["conflict"]            # 앤트로픽 주주 회사에는 안내가 붙는다


def test_single_stock_research(work):
    w = work("--codes", "usa", "--ask", "가격이\n꺾였나?")
    e, ed = editions(w.out)[0][0], editions(w.out)[1]
    assert e["kind"] == "stock" and e["id"].endswith("-USA") and e["picks"] == [] and e["studied"][0]["name"] == "미국회사"
    assert "가격이 꺾였나?" in (w.folder / "dossier-USA.md").read_text(encoding="utf-8") and ed["ask"] == "가격이 꺾였나?"
    assert f"/#/ai/{e['id']}" in w.said[-1]
    for codes, why in (("ZZZZ", "자료에 없습니다"), ("USA,USB,USC,USD,000000", "4종목까지")):
        w = work("--codes", codes)
        assert w.code == 1 and why in w.said[0]


def test_stock_can_be_given_by_name():
    stocks = {"000660": {"name": "SK하이닉스"}, "034730": {"name": "SK"}, "402340": {"name": "SK스퀘어"}, "MU": {"name": "마이크론", "eng": "Micron Technology"}}
    assert [run.find(stocks, t) for t in ("000660", "sk 하이닉스", "SK", "micron technology", "mu")] == ["000660", "000660", "034730", "MU", "MU"]
    with pytest.raises(desk.Stop, match="SK스퀘어 402340"):
        run.find(stocks, "스퀘")