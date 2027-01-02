import zipfile
from datetime import datetime, timedelta

import pytest
import requests

from collector import util, webcache

NOW = datetime(2027, 1, 2, 18, 0, tzinfo=util.KST)


class Web:
    """가짜 사이트: 몇 번 불렸는지 센다"""
    def __init__(self):
        self.n = 0

    def get(self, url, params=None, timeout=0, **kw):
        self.n += 1
        r = requests.Response()
        r.status_code, r._content, r.encoding, r.url = (403 if "막힘" in url else 200), '{"값": 1}'.encode(), "utf-8", url
        return r


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(util.time, "sleep", lambda s: None)
    monkeypatch.delenv("WEB_REUSE", raising=False)
    yield
    webcache.stop()


def record(tmp_path, monkeypatch):
    f, w = tmp_path / "web.zip", Web()
    monkeypatch.setenv("WEB_SAVE", str(f))
    monkeypatch.setenv("DART_API_KEY", "비밀키123")
    assert webcache.start(NOW) == NOW and not webcache.reusing()
    util.get(w, "http://a", params={"crtfc_key": "비밀키123", "x": 1})
    with pytest.raises(requests.HTTPError):
        util.get(w, "http://막힘")
    assert webcache.save() == 2
    return f, w


def test_second_run_uses_saved_answers(tmp_path, monkeypatch):
    f, _ = record(tmp_path, monkeypatch)
    w = Web()
    monkeypatch.setenv("WEB_REUSE", str(f))
    later = NOW + timedelta(hours=20)
    assert webcache.start(later) == NOW == util.now_kst() and webcache.reusing()       # 기준 시각은 자료를 모은 때
    assert util.get(w, "http://a", params={"x": 1, "crtfc_key": "비밀키123"}).json() == {"값": 1} and w.n == 0
    with pytest.raises(requests.HTTPError):       # 실패했던 주소도 다시 기다리지 않는다
        util.get(w, "http://막힘")
    assert w.n == 0
    util.get(w, "http://새주소")                    # 모아 둔 것에 없으면 평소처럼 받는다
    assert w.n == 1 and webcache.hits == 2 and webcache.misses == 1


def test_no_key_is_written(tmp_path, monkeypatch):
    f, _ = record(tmp_path, monkeypatch)
    z = zipfile.ZipFile(f)
    assert all("비밀키".encode() not in z.read(n) and "비밀키" not in n for n in z.namelist())
    a = webcache.key("http://a/비밀키123/b", {"k": "비밀키123"})
    monkeypatch.setenv("DART_API_KEY", "다른키")
    assert a == webcache.key("http://a/다른키/b", {"k": "다른키"})      # 키가 바뀌어도 같은 주소로 본다


def test_old_or_broken_file_is_ignored(tmp_path, monkeypatch):
    f, _ = record(tmp_path, monkeypatch)
    monkeypatch.setenv("WEB_REUSE", str(f))
    late = NOW + timedelta(hours=webcache.MAX_HOURS + 1)
    assert webcache.start(late) == late and not webcache.reusing()
    f.write_bytes(b"x")
    assert webcache.start(NOW) == NOW and not webcache.reusing()
