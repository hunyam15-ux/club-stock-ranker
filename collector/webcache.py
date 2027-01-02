"""받아 둔 자료로 다시 계산하기: 정해진 시각의 갱신은 밖에서 받은 응답을 파일 하나에 모아 두고(WEB_SAVE), 점수·화면·조사를 고쳐 올렸을 때는
그 응답을 그대로 다시 써서(WEB_REUSE) 계산만 새로 한다. 계산 코드는 어느 쪽이든 똑같이 전부 돈다.

- util.get 을 지나는 요청만 모은다. 모아 둔 것에 없는 주소는 평소처럼 밖에서 받는다.
- 다시 계산할 때의 '지금'은 자료를 모은 시각이다(main.py). 그래야 날짜가 든 주소가 맞고 화면의 기준 시각도 사실과 같다.
- 인증키는 남기지 않는다: 주소에서 키를 지운 뒤 해시로만 적는다.
- 파일이 없거나 MAX_HOURS 보다 오래됐거나 망가졌으면 처음부터 새로 받는다."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import zipfile
from datetime import datetime
from pathlib import Path

import requests

MAX_HOURS = 62          # 토요일 아침에 모은 자료를 월요일 오후 갱신 전까지 쓸 수 있는 길이
SECRETS = ("DART_API_KEY", "KRX_API_KEY", "ECOS_API_KEY")
_lock = threading.Lock()
_old: zipfile.ZipFile | None = None
_names: set[str] = set()
_new: dict[str, bytes] | None = None
_at: datetime | None = None
hits = misses = 0


def key(url: str, params: dict | None) -> str:
    s = url + "?" + json.dumps(sorted((str(k), str(v)) for k, v in (params or {}).items()), ensure_ascii=False)
    for n in SECRETS:
        v = os.environ.get(n, "").strip()
        if v:
            s = s.replace(v, "*")
    return hashlib.sha256(s.encode()).hexdigest()


def start(now: datetime) -> datetime:
    """환경변수를 보고 모드를 정한다. 돌려주는 값은 이번 계산의 '지금'(다시 쓰기면 자료를 모은 시각)"""
    global _old, _new, _names, _at, hits, misses
    stop()
    hits = misses = 0
    src = os.environ.get("WEB_REUSE", "").strip()
    if src and Path(src).exists():
        try:
            z = zipfile.ZipFile(src)
            when = datetime.fromisoformat(z.read("at").decode())
            if 0 <= (now - when).total_seconds() <= MAX_HOURS * 3600:
                _old, _names, _at = z, set(z.namelist()), when
                return when
            z.close()
        except Exception:  # noqa: BLE001  망가진 파일이면 새로 받는다
            pass
    if os.environ.get("WEB_SAVE", "").strip():
        _new = {"at": now.isoformat().encode()}
    return now


def stop() -> None:
    global _old, _new, _names, _at
    if _old:
        _old.close()
    _old, _new, _names, _at = None, None, set(), None


def at() -> datetime | None:
    """다시 계산하는 중이면 자료를 모은 시각, 아니면 None"""
    return _at


def reusing() -> bool:
    return _old is not None


def load(url: str, params: dict | None) -> requests.Response | None:
    global hits, misses
    if _old is None:
        return None
    k = key(url, params)
    with _lock:
        if k not in _names:
            misses += 1
            return None
        hits += 1
        raw = _old.read(k)
    head, body = raw.split(b"\n", 1)
    h = json.loads(head)
    r = requests.Response()
    r.status_code, r._content, r.encoding, r.url = h["status"], body, h["encoding"], url
    r.headers["Content-Type"] = h["type"]
    return r


def keep(url: str, params: dict | None, r: requests.Response) -> None:
    if _new is not None:
        head = json.dumps({"status": r.status_code, "encoding": r.encoding, "type": r.headers.get("Content-Type", "")}).encode()
        with _lock:
            _new[key(url, params)] = head + b"\n" + r.content


def save() -> int:
    """끝까지 잘 돈 갱신만 부른다 → 반쪽짜리 자료가 남지 않는다"""
    if _new is None:
        return 0
    p = Path(os.environ["WEB_SAVE"])
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for k, v in _new.items():
            z.writestr(k, v)
    return len(_new) - 1
