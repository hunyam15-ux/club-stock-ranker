import pytest

from collector import strategy
from collector.dart import Dart
from collector.groups import corp_name, group_of, link_groups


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


def test_value_seat_skips_holding_companies():
    def s(c, v, h=False):
        return {"code": c, "name": c, "group": c, "is_holdco": h, "pick": {"score": 50, "value": v, "quality": 60}}
    pool = [s("지주", 95, True), s("공장", 90), s("은행", 85)]
    f = lambda skip: [x["code"] for x in strategy.value_picks(pool, [], {}, {"value_slots": {"n": 2, "min_value": 70, "exit_value": 50, "min_quality": 50, "skip_holdco": skip}}, set())]  # noqa: E731
    assert f(True) == ["공장", "은행"] and f(False) == ["지주", "공장"]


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
