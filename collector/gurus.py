"""현인들의 포트폴리오(참고용) — 미국 SEC EDGAR 13F-HR 공시(분기, 약 45일 늦게 공개)에서 직접 읽는다.

- 13F 는 미국 상장 주식(롱)만 담는다. 파브라이처럼 한국·터키·인도 비중이 큰 투자자는 일부만 보인다.
- 숫자는 공시 원값(정보표 value, 주식 수)에서 계산한다. 종목명은 공시의 발행사 이름 그대로.
- SEC 자동 접근 규칙: 연락처가 든 User-Agent, 초당 10회 이하.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .util import get, log, now_kst

UA = {"User-Agent": "club-stock-ranker research (hunyam15-ux@users.noreply.github.com)",
      "Accept-Encoding": "gzip, deflate"}

GURUS = [
    {"id": "buffett", "name": "워런 버핏", "fund": "Berkshire Hathaway", "cik": 1067983, "match": "BERKSHIRE",
     "style": "경제적 해자 + 합리적 가격, 초장기 보유", "note": "본인 회사(버크셔) 자회사 지분은 13F 에 없음"},
    {"id": "pabrai", "name": "모니시 파브라이", "fund": "Dalal Street, LLC", "cik": 1549575, "match": "DALAL",
     "style": "단도(Dhandho): 하방은 작고 상방은 큰 소수 집중", "note": "한국·터키·인도 등 미국 밖 보유는 13F 에 없음"},
    {"id": "lilu", "name": "리루", "fund": "Himalaya Capital", "cik": 1709323, "match": "HIMALAYA",
     "style": "버핏·멍거식 장기 집중, 아시아 가치주", "note": ""},
    {"id": "klarman", "name": "세스 클라만", "fund": "Baupost Group", "cik": 1061768, "match": "BAUPOST",
     "style": "안전마진 극대화, 현금을 무기로", "note": "채권·사모 자산은 13F 에 없음"},
    {"id": "ackman", "name": "빌 애크먼", "fund": "Pershing Square", "cik": 1336528, "match": "PERSHING",
     "style": "소수 우량 기업 집중 + 행동주의", "note": ""},
]


def _seed() -> dict:
    p = Path(__file__).resolve().parents[1] / "site" / "data" / "gurus_seed.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("gurus", {})
    except (OSError, ValueError):
        return {}


def _sec(sess, url: str):
    return get(sess, url, headers=UA, timeout=40, sleep=0.25)


def _latest_13f(sess, cik: int, n: int = 2) -> tuple[str, list[dict]]:
    js = _sec(sess, f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    rec = js.get("filings", {}).get("recent", {})
    out = []
    for form, acc, fd, rd in zip(rec.get("form", []), rec.get("accessionNumber", []), rec.get("filingDate", []),
                                 rec.get("reportDate", [])):
        if form == "13F-HR":
            out.append({"acc": acc, "filed": fd, "period": rd})
        if len(out) >= n:
            break
    return js.get("name", ""), out


def _infotable(sess, cik: int, acc: str) -> list[dict]:
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
    idx = _sec(sess, base + "/index.json").json()
    names = [it["name"] for it in idx.get("directory", {}).get("item", []) if it["name"].lower().endswith(".xml")]
    cand = [x for x in names if "primary_doc" not in x.lower()] or names
    rows: dict[str, dict] = {}
    for nm in cand:
        text = _sec(sess, f"{base}/{nm}").text
        if "infoTable" not in text:
            continue
        text = re.sub(r'\sxmlns(:\w+)?="[^"]+"', "", text)
        text = re.sub(r"<(/?)\w+:", r"<\1", text)
        root = ET.fromstring(text)
        for it in root.iter("infoTable"):
            if (it.findtext("putCall") or "").strip():
                continue  # 옵션 포지션은 제외(주식 보유만)
            cusip = (it.findtext("cusip") or "").strip()
            val = float(it.findtext("value") or 0)
            sh = float(it.findtext("shrsOrPrnAmt/sshPrnamt") or 0)
            d = rows.setdefault(cusip, {"cusip": cusip, "name": (it.findtext("nameOfIssuer") or "").strip(),
                                        "cls": (it.findtext("titleOfClass") or "").strip(), "value": 0.0, "shares": 0.0})
            d["value"] += val
            d["shares"] += sh
        break
    return list(rows.values())


def fetch(sess, out_path: Path, max_age_days: int = 3) -> dict:
    """gurus.json 이 max_age_days 보다 오래됐을 때만 다시 받는다(13F 는 분기마다)."""
    today = now_kst()
    if out_path.exists():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            if old.get("fetched") and not any(g.get("error") or g.get("seed") for g in old.get("gurus", [])) and (today.date() - __import__("datetime").date.fromisoformat(old["fetched"])).days < max_age_days:
                return old
        except ValueError:
            pass
    res = {"fetched": today.strftime("%Y-%m-%d"), "source": "SEC EDGAR 13F-HR", "gurus": []}
    for g in GURUS:
        try:
            name, fl = _latest_13f(sess, g["cik"])
            if g["match"] not in name.upper():
                raise RuntimeError(f"CIK {g['cik']} 이름 불일치: {name}")
            if not fl:
                raise RuntimeError("13F-HR 없음")
            cur = _infotable(sess, g["cik"], fl[0]["acc"])
            prv = _infotable(sess, g["cik"], fl[1]["acc"]) if len(fl) > 1 else []
            tot = sum(x["value"] for x in cur) or 1
            pmap = {x["cusip"]: x for x in prv}
            hold = []
            for x in sorted(cur, key=lambda x: -x["value"]):
                p = pmap.get(x["cusip"])
                if not p:
                    chg = "신규"
                elif x["shares"] > p["shares"] * 1.02:
                    chg = f"추가 +{(x['shares'] / p['shares'] - 1) * 100:.0f}%"
                elif x["shares"] < p["shares"] * 0.98:
                    chg = f"축소 {(x['shares'] / p['shares'] - 1) * 100:.0f}%"
                else:
                    chg = "유지"
                hold.append({"name": x["name"], "cls": x["cls"], "pct": round(x["value"] / tot * 100, 2),
                             "value_usd": x["value"], "change": chg})
            curset = {x["cusip"] for x in cur}
            sold = [p["name"] for p in prv if p["cusip"] not in curset]
            pcts = [h["pct"] for h in hold]
            res["gurus"].append({**{k: g[k] for k in ("id", "name", "fund", "style", "note")}, "filer": name,
                                 "period": fl[0]["period"], "filed": fl[0]["filed"], "n": len(hold),
                                 "total_usd": tot, "top1": round(pcts[0], 1) if pcts else None,
                                 "top5": round(sum(pcts[:5]), 1), "holdings": hold[:12], "sold": sold[:8],
                                 "url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={g['cik']}&type=13F-HR"})
            log.info("13F %s: %s %d종목", g["name"], fl[0]["period"], len(hold))
        except Exception as e:  # noqa: BLE001
            log.warning("13F %s 실패: %s", g["name"], e)
            sd = _seed().get(g["id"])
            if sd:
                hs = [{"name": h[0], "pct": h[1], "change": h[2] or "—"} for h in sd["holdings"]]
                pcts = [h["pct"] for h in hs]
                res["gurus"].append({**{k: g[k] for k in ("id", "name", "fund", "style", "note")}, "period": sd["period"],
                                     "filed": sd["filed"], "n": sd["n"], "total_usd": sd["total_usd"], "top1": pcts[0],
                                     "top5": round(sum(pcts[:5]), 1), "holdings": hs, "sold": sd.get("sold", []),
                                     "url": sd["src"], "seed": True})
            else:
                res["gurus"].append({**{k: g[k] for k in ("id", "name", "fund", "style", "note")}, "error": str(e)[:120]})
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res
