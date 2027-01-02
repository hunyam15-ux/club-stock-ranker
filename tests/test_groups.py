from datetime import datetime

import pytest

from collector import strategy
from collector.dart import Dart
from collector.groups import corp_name, group_of, is_holdco, link_groups


def test_renamed_and_nested_groups():
    assert group_of("IPARK현대산업개발") == group_of("HDC") == "HDC"                 # 이름이 바뀐 자회사와 지주사
    assert group_of("이수스페셜티케미컬") == group_of("이수페타시스") and group_of("한올바이오파마") == group_of("대웅제약")
    assert group_of("풍산홀딩스") == group_of("풍산") and group_of("HD현대") == group_of("HD건설기계") == "HD현대"
    assert group_of("에스엠") == "카카오" and group_of("에스엠코어") != "카카오"
    assert corp_name("에이치디씨 주식회사") == "HDC" and corp_name("(주)새이름") == "새이름"


def test_largest_shareholder_links_groups():
    def r(n, h=None):
        return {"name": n, "group": group_of(n), "dart": {"holder": {"name": h}} if h else {}}
    L = [r("가나"), r("새이름산업", "(주)가나"), r("손자회사", "새이름산업"), r("남남", "홍길동")]
    assert link_groups(L) == 2 and {x["group"] for x in L[:3]} == {"가나"} and L[3]["group"] == "남남"


def test_de_facto_holding_company():
    about = ["반도체/디스플레이 공정에 사용되는 유틸리티 장비 및 계열회사 관리 사업을 영위하고 있음."]      # '지주회사'라는 말이 없다
    assert is_holdco({"code": "029460", "name": "케이씨", "summary": about})
    assert not is_holdco({"code": "281820", "name": "케이씨텍", "summary": about})                       # 자회사는 그대로
    assert is_holdco({"code": "1", "name": "가나홀딩스"}) and not is_holdco({"code": "1", "name": "가나지주", "is_financial": True})


def test_value_seat_skips_holding_companies():
    def s(c, v, h=False):
        return {"code": c, "name": c, "group": c, "is_holdco": h, "pick": {"score": 50, "value": v, "quality": 60}}
    pool = [s("지주", 95, True), s("공장", 90), s("은행", 85)]
    f = lambda skip: [x["code"] for x in strategy.value_picks(pool, [], {}, {"value_slots": {"n": 2, "min_value": 70, "exit_value": 50, "min_quality": 50, "skip_holdco": skip}}, set())]  # noqa: E731
    assert f(True) == ["공장", "은행"] and f(False) == ["지주", "공장"]


def test_corrected_contracts_are_not_counted_as_new_orders(tmp_path, monkeypatch):
    monkeypatch.setenv("DART_API_KEY", "x")
    d = Dart(None, tmp_path)
    names = ["[기재정정]단일판매ㆍ공급계약체결"] * 7 + ["단일판매ㆍ공급계약체결", "단일판매ㆍ공급계약해지"]   # 정정이 최신 6건을 다 차지해도 새 계약을 찾는다
    monkeypatch.setattr(d, "_call", lambda *a, **k: {"list": [{"report_nm": n, "rcept_no": str(i), "rcept_dt": "20261217"} for i, n in enumerate(names)]})
    monkeypatch.setattr(d, "_order_detail", lambda no: {"pct_of_sales": 10.0, "amount_won": 1e9})
    got = d.orders("1", datetime(2027, 1, 1))
    assert got["count"] == 1 and got["sum_pct_of_sales"] == 10.0 and got["items"][0]["rcept_no"] == "7"


def test_dart_outage_does_not_retry_for_every_stock(tmp_path, monkeypatch):
    calls = []

    class Down:
        def get(self, url, **k):
            calls.append(url)
            raise ConnectionError("down")
    monkeypatch.setenv("DART_API_KEY", "x")
    monkeypatch.setattr("collector.util.time.sleep", lambda s: None)
    monkeypatch.setattr(Dart, "_bad", [0])
    d = Dart(Down(), tmp_path)
    for _ in range(50):
        with pytest.raises(Exception):
            d.corp_code("005930")
    assert len(calls) == 3                       # 한 번(재시도 포함)만
    calls.clear()
    for _ in range(50):
        with pytest.raises(Exception):
            Dart(Down(), tmp_path)._call("list")
    assert len(calls) == 2 * Dart.MAX_BAD        # 여섯 번 잇따라 실패하면 그만 부른다


def test_target_from_what_the_holding_company_owns():
    from pathlib import Path

    import yaml

    from collector import thesis
    cfg = yaml.safe_load((Path(__file__).parent.parent / "config" / "scoring.yaml").read_text(encoding="utf-8"))
    r, px = {"code": "029460", "price": 53600.0, "mcap_eok": 5907.0}, {"281820": 103700, "064760": 175400}
    target, txt, each = thesis.nav_target(r, px, cfg)
    assert round(each, -2) == 117500 and round(target, -2) == 64600 and "케이씨텍 지분 3,685억" in txt      # 발표자료와 같은 값
    assert thesis.nav_target(r, {**px, "281820": 51850}, cfg)[0] < target      # 자회사 주가가 내리면 목표가도 내린다
    assert thesis.nav_target(r, {"281820": 103700}, cfg) is None and thesis.nav_target({**r, "code": "005930"}, px, cfg) is None
