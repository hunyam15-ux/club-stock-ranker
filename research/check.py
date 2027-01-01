"""근거 검사. Claude 의 답을 그대로 믿지 않고 코드로 한 번 더 본다.

1. 근거로 적은 자료 줄 이름이 있는가, 적은 주소가 읽은 페이지 목록에 있고 지금 열어도 있는 페이지인가 → 아니면 그 근거를 지운다
2. 남은 근거가 하나도 없는 주장, 자료만 근거인데 숫자가 자료와 다른 주장은 지운다
3. 출처가 웹이면 그 페이지를 직접 열어 숫자가 있는지 찾아본다 → 결과를 check 에 적어 화면에 보여 준다
4. 지웠거나 확인하지 못한 것은 notes 에 적는다. 조사한 Claude 가 보고 원문을 다시 열어 고친다

check 값: data 자료의 숫자와 일치 · page 원문에서 숫자를 찾음 · link 링크만 확인(숫자가 없거나 페이지를 못 엶)
          nofind 페이지는 열었지만 숫자를 못 찾음
기계가 보는 것은 여기까지다. 문장의 해석이 맞는지는 확인하지 못한다.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from collector.util import session

log = logging.getLogger("research")

SCALE = {"조": 1e12, "억": 1e8, "백만": 1e6, "만": 1e4, "trillion": 1e12, "tn": 1e12, "t": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9,
         "million": 1e6, "mn": 1e6, "m": 1e6, "": 1.0}
_N = r"(\d[\d,]*(?:\.\d+)?)"
AMOUNT = re.compile(
    rf"(?P<jo>\d[\d,]*)\s*조\s*(?P<eok>\d[\d,]*)\s*억"                                   # 3조 4,000억
    rf"|(?P<eok2>\d[\d,]*)\s*억\s*(?P<man>\d[\d,]*)\s*만"                                # 17억 2,100만
    rf"|{_N}\s*(?P<pct>%|％|퍼센트|percent|per cent|pct)"
    rf"|{_N}\s*(?P<x>배|times\b|-?fold\b|x\b)"
    rf"|(?P<cur>\$|US\$|₩|€|£)\s*{_N}\s*(?P<s1>조|억|만|trillion|billion|million|tn|bn|mn|[tbm]\b)?"   # $3.4 billion
    rf"|{_N}\s*(?P<s2>조|억|백만|만|trillion|billion|million)?\s*(?P<won>원|달러|유로|won|dollars|euros?\b)"   # 34억 달러
    rf"|{_N}\s*(?P<s3>조|억|trillion|billion)", re.I)
THOUSAND = re.compile(r"(\d)천\s?(\d{1,3})?(?=\s?(?:억|만|원|달러|유로))")                     # 8천992억 → 8992억


def amounts(text: str) -> list[tuple[str, float, float, str]]:
    """글 속의 비율·배수·금액: (종류, 값, 반올림 여유, 원래 글자). 날짜나 제품 번호처럼 단위가 없는 숫자는 보지 않는다."""
    out = []
    text = THOUSAND.sub(lambda m: str(int(m[1]) * 1000 + int(m[2] or 0)), text or "")
    for m in AMOUNT.finditer(text):
        g = m.groupdict()
        if g["jo"] or g["eok2"]:
            big, small, unit = (g["jo"], g["eok"], 1e8) if g["jo"] else (g["eok2"], g["man"], 1e4)   # 조+억, 억+만: 큰 단위는 작은 단위의 만 배
            out.append(("money", float(big.replace(",", "")) * unit * 1e4 + float(small.replace(",", "")) * unit, unit / 2, m.group(0)))
            continue
        raw = next(x for x in m.groups() if x and re.fullmatch(r"\d[\d,]*(?:\.\d+)?", x)).replace(",", "")
        kind = "pct" if g["pct"] else "x" if g["x"] else "money"
        mul = SCALE[(g["s1"] or g["s2"] or g["s3"] or "").lower()] if kind == "money" else 1.0
        half = 0.5 * 10 ** -(len(raw.split(".")[1]) if "." in raw else 0)
        out.append((kind, float(raw) * mul, half * mul, m.group(0).strip()))
    return out


def missing(text: str, pool: list) -> list[str]:
    """text 의 숫자 가운데 pool 에 없는 것. 1% 안쪽 차이와 반올림은 같은 숫자로 본다."""
    return [raw for kind, v, half, raw in amounts(text)
            if not any(k == kind and abs(v - w) <= max(half, 0.01 * max(v, w)) for k, w, _, _ in pool)]


def norm(url: str) -> str:
    u = urlsplit(url.strip())
    q = "&".join(p for p in u.query.split("&") if p and not p.lower().startswith(("utm_", "fbclid", "gclid")))
    return f"{(u.hostname or '').removeprefix('www.')}{u.path.rstrip('/')}{'?' + q if q else ''}"


class Pages:
    """출처 페이지를 열어 글자만 꺼낸다. 없는 페이지(404)는 빈 글자, 못 연 페이지는 None.
    store 를 주면 읽은 글을 적어 두고, 같은 조사를 다시 검사할 때는 못 열었던 페이지만 다시 연다."""

    def __init__(self, store: Path | None = None):
        self.store = store
        self.cache: dict[str, str | None] = json.loads(store.read_text(encoding="utf-8")) if store and store.exists() else {}

    def load(self, urls) -> None:
        new = [u for u in dict.fromkeys(urls) if u not in self.cache]
        with ThreadPoolExecutor(8) as ex:
            self.cache.update(zip(new, ex.map(self._open, new)))
        if self.store and new:
            self.store.write_text(json.dumps({u: t for u, t in self.cache.items() if t is not None}, ensure_ascii=False), encoding="utf-8")

    def text(self, url: str) -> str | None:
        self.load([url])
        return self.cache[url]

    def _open(self, url: str, again: bool = True) -> str | None:
        u = urlsplit(url)
        host = u.hostname or ""
        try:
            ipaddress.ip_address(host)
            return None                       # 숫자 주소(내부망일 수 있음)는 열지 않는다
        except ValueError:
            pass
        if u.scheme not in ("http", "https") or "." not in host:
            return None
        try:
            raw, t0 = b"", time.time()
            with session() as sess, sess.get(url, timeout=(5, 15), stream=True) as r:
                if r.status_code in (404, 410):
                    return ""
                if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
                    return None
                for part in r.iter_content(65536):
                    raw += part
                    if len(raw) > 3_000_000 or time.time() - t0 > 25:
                        break
            return page_text(raw)
        except Exception as e:  # noqa: BLE001  출처 하나를 못 열어도 조사는 계속한다
            if again and "Timeout" in type(e).__name__:   # 잠깐 느린 사이트 때문에 확인 표시가 빠지지 않게 한 번 더
                return self._open(url, again=False)
            log.info("출처를 못 엶 %s: %s", host, type(e).__name__)
            return None


def page_text(raw: bytes) -> str | None:
    """HTML → 글자. 자바스크립트로만 그리는 페이지처럼 글이 거의 없으면 못 연 것으로 본다."""
    import lxml.html
    for enc in ("utf-8", "cp949"):
        try:
            s = raw.decode(enc)
            break
        except UnicodeDecodeError:
            s = raw.decode("utf-8", "replace")
    doc = lxml.html.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", s))
    for bad in doc.xpath("//script|//style|//noscript"):
        bad.drop_tree()
    text = re.sub(r"\s+", " ", " ".join(doc.itertext()))   # 표의 칸끼리 숫자가 붙지 않게 사이를 띄운다
    return text if len(text) >= 800 else None


class Checker:
    def __init__(self, facts: dict, found: dict[str, dict], pages: Pages):
        self.facts, self.pages = facts, pages
        self.found = {norm(u): (u, v) for u, v in found.items()}
        self.pool = amounts(" / ".join(v["text"] for v in facts.values()))
        self.count = {"data": 0, "page": 0, "link": 0, "nofind": 0}
        self.dropped: list[dict] = []
        self.notes: list[str] = []

    def refs(self, refs: list[str]) -> tuple[list[str], list[dict]]:
        """(자료 줄 이름들, 웹 출처들). 실제로 없는 근거는 버린다."""
        keys, web = [], []
        for r in dict.fromkeys(r.strip().strip("[]") for r in refs):
            if r in self.facts:
                keys.append(r)
                continue
            url, v = self.found.get(norm(r), ("", {}))
            if not url:
                self.notes.append(f"쓸 수 없는 근거 — 자료에도 pages 에도 없습니다: {r}")
            elif self.pages.text(url) == "":
                self.notes.append(f"쓸 수 없는 근거 — 없는 페이지입니다(404): {url}")
            else:
                web.append({"url": url, "title": v.get("title") or url, "age": v.get("age")})
        return keys, web

    def claim(self, c: dict, text: str, need_ref: bool = True) -> dict | None:
        """근거를 실제 있는 것으로 바꾸고 check 를 단다. 쓸 수 없는 주장이면 None."""
        keys, web = self.refs(c.get("refs") or [])
        out = {**{k: v for k, v in c.items() if k != "refs"}, "data": keys, "web": web}
        if not web:
            lost = missing(text, self.pool)
            if lost or (need_ref and not keys):
                self.dropped.append({"text": text, "why": "자료에 없는 숫자: " + ", ".join(lost) if lost else "확인되는 근거가 없음"})
                self.notes.append(f"지운 주장 — {self.dropped[-1]['why']}: {text}")
                return None
            if not keys:
                return {**out, "check": None}   # "찾지 못했습니다" 같은 답
            out["check"] = "data"
        else:
            pool = self.pool if keys else []    # 자료 줄도 근거로 달았으면 자료에 있는 숫자는 확인된 것으로 본다
            if not amounts(text):
                out["check"] = "link"
            elif not missing(text, pool):
                out["check"] = "data"
            else:
                opened = [t for w in web if (t := self.pages.text(w["url"]))]
                left = missing(text, pool + [a for t in opened for a in amounts(t)])
                out["check"] = "link" if not opened else "nofind" if left else "page"
                if left:
                    self.notes.append(f"{'원문에서 못 찾은 숫자' if opened else '페이지를 열지 못해 확인하지 못한 숫자'} — {', '.join(left)}: {text} ({' '.join(w['url'] for w in web)})")
        self.count[out["check"]] += 1
        return out

    def dossier(self, d: dict) -> dict:
        def each(rows, *fields, need_ref=True):
            return [x for r in rows if (x := self.claim(r, " ".join(r[f] for f in fields), need_ref))]
        out = {**d, "bull": each(d["bull"], "title", "text"), "bear": each(d["bear"], "title", "text"),
               "catalysts": each(d["catalysts"], "when", "what"), "answers": each(d["answers"], "a", need_ref=False),
               "valuation": self.claim(d["valuation"], d["valuation"]["text"], need_ref=False)}
        out["unchecked"] = self.loose(d["conclusion"], out)
        if out["unchecked"]:
            self.notes.append(f"결론에만 있고 근거가 없는 숫자 — {', '.join(out['unchecked'])}")
        return out

    def summary(self) -> str:
        n = self.count
        return (f"근거 {sum(n.values())}건: 자료와 일치 {n['data']}, 원문에서 확인 {n['page']}, 출처만 {n['link']}, "
                f"원문에서 못 찾음 {n['nofind']}. 지운 주장 {len(self.dropped)}건")

    def loose(self, text: str, dossier: dict) -> list[str]:
        """근거를 따로 달지 않는 요약 문장에서, 자료에도 조사서의 확인된 주장에도 없는 숫자"""
        said = [c.get("title", "") + " " + c.get("text", "") + " " + c.get("a", "") + " " + c.get("when", "") + " " + c.get("what", "")
                for k in ("bull", "bear", "catalysts", "answers") for c in dossier[k]]
        said += [(dossier["valuation"] or {}).get("text", ""), *dossier["breakers"]]
        return missing(text, self.pool + amounts(" / ".join(said)))
