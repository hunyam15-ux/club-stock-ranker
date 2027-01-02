"""케이씨 그룹 DART 원문 모으기 (발표 준비용, 한 번만 실행).
인증키는 환경변수로만 읽고 파일·화면에 남기지 않는다."""
import gzip, html, io, json, os, re, sys, time, zipfile
from pathlib import Path
import xml.etree.ElementTree as ET
import requests

BASE = "https://opendart.fss.or.kr/api"
KEY = os.environ.get("DART_API_KEY", "").strip()
OUT = Path(os.environ.get("OUT", "kc_dart"))
LISTED = {"케이씨": "029460", "케이씨텍": "281820", "티씨케이": "064760"}
UNLISTED = ["케이씨이앤씨", "케이씨이노베이션", "케이씨인더스트리얼", "케이씨파츠텍", "케이씨투자파트너스"]
ALIAS = {"케이씨파츠텍": ["티이엠"]}
START, END = "20250101", "20270102"


def clean(s):
    s = str(s)
    return s.replace(KEY, "***") if KEY else s


def call(name, raw=False, **p):
    for n in range(3):
        try:
            r = requests.get(f"{BASE}/{name}", params={"crtfc_key": KEY, **p}, timeout=60)
            time.sleep(0.2)
            return r.content if raw else r.json()
        except Exception as e:
            err = clean(type(e).__name__)      # 주소에 키가 들어 있어 오류 본문은 남기지 않는다
            time.sleep(2 * (n + 1))
    print("실패", name, err)
    return b"" if raw else {"status": "ERR"}


def norm(s):
    return re.sub(r"\(주\)|주식회사|㈜|\s", "", s or "")


def corp_codes():
    z = zipfile.ZipFile(io.BytesIO(call("corpCode.xml", raw=True)))
    rows = [(e.findtext("corp_code"), (e.findtext("corp_name") or "").strip(), (e.findtext("stock_code") or "").strip())
            for e in ET.fromstring(z.read(z.namelist()[0])).iter("list")]
    found = {}
    for n, sc in LISTED.items():
        found[n] = [c for c, _, s in rows if s == sc]
    for n in UNLISTED:
        names = {norm(n), *map(norm, ALIAS.get(n, []))}
        found[n] = [c for c, nm, s in rows if norm(nm) in names and not s]   # 동명 회사가 있을 수 있어 모두 적어 둔다
    return found


def to_text(b):
    for enc in ("utf-8", "cp949"):
        try:
            t = b.decode(enc); break
        except UnicodeDecodeError:
            t = b.decode("utf-8", "replace")
    t = re.sub(r"(?i)</(td|th|te|tu)>", " | ", t)
    t = re.sub(r"(?i)</(tr|p|title|table)>|<br\s*/?>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t\u00a0]+", " ", t)).strip()


def document(rcept, path):
    b = call("document.xml", raw=True, rcept_no=rcept)
    try:
        z = zipfile.ZipFile(io.BytesIO(b))
    except zipfile.BadZipFile:
        print("원문 없음", rcept); return
    txt = "\n\n".join(f"##### {n}\n{to_text(z.read(n))}" for n in z.namelist())
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write(clean(txt))


def listing(corp, bgn=START, **kw):
    rows, page = [], 1
    while True:
        d = call("list.json", corp_code=corp, bgn_de=bgn, end_de=END, page_no=page, page_count=100, **kw)
        rows += d.get("list", [])
        if page >= int(d.get("total_page", 1) or 1):
            return rows
        page += 1


def want(name, rows):
    """받을 원문: 정기보고서 최근 2건, 감사보고서, 수주·자사주·판매수수료 관련 공시"""
    reg = [r for r in rows if re.search(r"(사업|분기|반기)보고서", r["report_nm"])][:2]
    aud = [r for r in rows if "감사보고서" in r["report_nm"]][:3] if name in UNLISTED else []
    key = [r for r in rows if re.search(r"공급계약|자기주식|타법인|영업\(잠정\)|특수관계인|기업가치", r["report_nm"])][:15] if name in LISTED else []
    seen, out = set(), []
    for r in reg + aud + key:
        if r["rcept_no"] not in seen:
            seen.add(r["rcept_no"]); out.append(r)
    return out


def main():
    if not KEY:
        sys.exit("DART_API_KEY 없음")
    OUT.mkdir(parents=True, exist_ok=True)
    codes = corp_codes()
    summary = {"corp": codes, "filings": {}}
    for name, cs in codes.items():
        for c in cs:
            d = OUT / f"{name}_{c}"; d.mkdir(exist_ok=True)
            save = lambda fn, o: (d / fn).write_text(clean(json.dumps(o, ensure_ascii=False, indent=1)), encoding="utf-8")
            save("company.json", call("company.json", corp_code=c))
            rows = listing(c); save("filings.json", rows)
            summary["filings"][f"{name}_{c}"] = len(rows)
            for r in want(name, rows):
                nm = re.sub(r"[^0-9A-Za-z가-힣]+", "_", r["report_nm"]).strip("_")[:40]
                document(r["rcept_no"], d / f"{r['rcept_dt']}_{nm}_{r['rcept_no']}.txt.gz")
            if name in LISTED:
                for y, rc in ((2025, "11011"), (2026, "11014")):
                    for api in ("otrCprInvstmntSttus", "hyslrSttus", "tesstkAcqsDspsSttus", "alotMatter"):
                        save(f"{api}_{y}_{rc}.json", call(f"{api}.json", corp_code=c, bsns_year=y, reprt_code=rc))
                    for fs in ("CFS", "OFS"):
                        save(f"fin_{fs}_{y}_{rc}.json", call("fnlttSinglAcntAll.json", corp_code=c, bsns_year=y, reprt_code=rc, fs_div=fs))
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in OUT.rglob("*"):          # 마지막 점검: 결과 파일에 키가 있으면 올리지 않는다
        if p.is_file():
            b = gzip.open(p).read() if p.suffix == ".gz" else p.read_bytes()
            if KEY.encode() in b:
                sys.exit("결과에 인증키가 섞여 있어 멈춤")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
