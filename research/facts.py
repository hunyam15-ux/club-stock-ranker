"""사이트 데이터(latest.json · us.json · 종목 상세) → 종목별 '사실표'.

Claude 에게 이 줄들을 주고, 답에는 줄 이름(op_q 등)을 근거로 적게 한다.
그래야 check.py 가 '그 숫자가 정말 자료에 있는가'를 기계적으로 확인할 수 있다.
값이 없으면 줄을 만들지 않는다(없는 숫자를 지어내지 않게).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from collector.util import get, session


class Source:
    """사이트 데이터가 있는 곳. 배포된 사이트 주소(https://…/data)나 폴더.
    keep 을 주면 처음 읽은 파일을 그 폴더에 두고 계속 쓴다: 조사하는 동안 사이트가 갱신돼도 숫자가 바뀌지 않는다."""

    def __init__(self, where: str | Path, keep: Path | None = None):
        self.where, self.keep = str(where).rstrip("/\\"), keep
        self.sess = session() if self.where.startswith("http") else None

    def read(self, name: str) -> dict:
        kept = self.keep / name if self.keep else None
        if kept and kept.exists():
            return json.loads(kept.read_text(encoding="utf-8"))
        d = get(self.sess, f"{self.where}/{name}").json() if self.sess else json.loads((Path(self.where) / name).read_text(encoding="utf-8"))
        if kept:
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return d


# ------------------------------------------------------------------ 표기
def won(v: float) -> str:
    return f"{v:,.0f}원"


def usd(v: float) -> str:
    return f"${v:,.2f}"


def eok(v: float) -> str:
    """억원 단위 → '798.0조원' · '8,412억원'"""
    return f"{v / 10000:,.1f}조원" if abs(v) >= 10000 else f"{v:,.0f}억원"


def usd_big(v: float) -> str:
    return f"{v / 1e12:,.2f}조 달러" if abs(v) >= 1e12 else f"{v / 1e8:,.0f}억 달러" if abs(v) >= 1e9 else f"{v / 1e8:,.1f}억 달러"


def sg(v: float) -> str:
    return f"{v:+,.0f}%" if abs(v) >= 10 else f"{v:+.1f}%"


def times(v: float) -> str:
    return f"{v:,.1f}배"


class Facts(dict):
    """줄 이름 → {"label", "text"}"""

    def put(self, key: str, label: str, value, fmt=str) -> None:
        if value is not None:
            self[key] = {"label": label, "text": fmt(value)}

    def lines(self, keys=None) -> str:
        return "\n".join(f"[{k}] {v['label']}: {v['text']}" for k, v in self.items() if keys is None or k in keys)


def x100(v):
    return None if v is None else v * 100


def common(f: Facts, s: dict) -> None:
    for k, name in (("ret_1m", "1개월"), ("ret_3m", "3개월"), ("ret_6m", "6개월"), ("ret_12m", "12개월")):
        f.put(k, f"주가 {name}", s.get(k), sg)
    f.put("vol", "1년 변동성", s.get("vol_annual"), lambda v: f"연 {v:.0f}%")
    fs = s.get("fscore")
    f.put("fscore", "재무 개선 점수(F-스코어)", fs if fs and fs[1] else None, lambda v: f"{v[1]}개 항목 중 {v[0]}개 통과")


# ------------------------------------------------------------------ 국내
def kr_stock(s: dict, price_date: str) -> dict:
    f, al, th = Facts(), s["alpha"], s.get("thesis") or {}
    # 전망이 몇 년 치인지는 목표가 근거 문장에만 들어 있다. 연초에는 아직 지난해 전망이라 '올해'라고 쓰면 틀린다
    y = re.search(r"(20\d\d)E", " ".join(th.get("target_basis") or []) + " ".join(th.get("ideas") or []))
    est = f"{y.group(1)}년" if y else "가장 가까운 해"
    f.put("price", f"현재가({price_date})", s["price"], won)
    f.put("mcap", "시가총액", s["mcap_eok"], eok)
    fp = s.get("fwd_per")
    f.put("fper", f"{est} 예상 이익 기준 PER", fp, lambda v: times(v) if v > 0 else "적자 예상")
    per = s.get("per")
    f.put("per", "최근 실적 기준 PER", per, lambda v: times(v) if v > 0 else "적자")
    f.put("pbr", "PBR", s.get("pbr"), times)
    f.put("roe", "ROE(최근 사업연도)", s.get("roe"), lambda v: f"{v:.1f}%")
    f.put("div", "배당수익률", s.get("div_yield"), lambda v: f"{v:.1f}%")
    f.put("op_q", f"영업이익({al.get('last_q')} 분기) 1년 전 대비", al.get("q_op_yoy"), sg)
    f.put("rev", f"{est} 이익 추정치 30일 변화", al.get("revision"), lambda v: f"{v:+.1f}%")
    f.put("surprise", f"영업이익 깜짝실적({al.get('surprise_q')})", al.get("surprise"), sg)
    common(f, s)
    f.put("range", "1년 최저~최고 사이 위치", s.get("range_pos"), lambda v: f"아래에서 {v * 100:.0f}% 지점")
    return {"code": s["code"], "name": s["name"], "market": "KR", "exchange": s["market"], "sector": s["sector"],
            "price": s["price"], "shares": (s["mcap_eok"] or 0) * 1e8 / s["price"] if s["price"] else None,
            "mcap_eok": s["mcap_eok"], "pick": s["pick"], "rev": al.get("revision"), "ret_3m": s.get("ret_3m"),
            "profit": bool(fp and fp > 0 and per and per > 0), "gate": s.get("gate"), "group": s.get("group"),
            "about": " ".join(s.get("summary") or []), "warnings": th.get("risks") or [], "facts": f}


def kr_detail(st: dict, d: dict) -> None:
    f = st["facts"]
    f.put("target", f"증권사 평균 목표가({d.get('cons_date')})", d.get("target_cons"),
          lambda v: f"{won(v)}, 현재가 대비 {sg((v / d['price'] - 1) * 100)}")
    f.put("ma200", "200일 평균 주가 대비", d.get("gap200"), sg)
    f.put("debt", f"부채비율({d.get('debt_basis') or '최근'})", d.get("debt_ratio"), lambda v: f"{v:.0f}%")
    if d.get("dilution_pct"):
        f.put("dilution", "전환사채·유상증자로 늘 수 있는 주식", d["dilution_pct"], lambda v: f"지금 주식 수의 {v:.1f}%")
    new = [o for o in (d.get("orders") or {}).get("items") or [] if "정정" not in o["title"] and o.get("amount_won")]   # 정정 공시는 예전 계약이다
    f.put("orders", "최근 6개월 새 수주 공시(최신 6건까지)", new or None, lambda v: f"{len(v)}건, 합계 {eok(sum(o['amount_won'] for o in v) / 1e8)}")

    real = [v["net_income"] / v["eps"] for _, v in sorted((d.get("annual") or {}).items()) if not v["estimate"] and v.get("eps") and v.get("net_income")]

    def row(v):
        cols = [("revenue", "매출"), ("op_income", "영업이익"), ("net_income", "순이익")]
        if v["estimate"] and real and v.get("eps") and v.get("net_income") and not 0.7 < v["net_income"] / v["eps"] / real[-1] < 1.4:
            cols.pop()   # 실적은 지배주주 몫인데 전망은 자회사 몫까지 더한 회사가 있다(HD현대 9,627억원 → 8.8조원). 나란히 두면 속는다
        return ", ".join(f"{n} {eok(v[k])}" for k, n in cols if v.get(k) is not None)
    for y, v in sorted((d.get("annual") or {}).items()):
        f.put(f"fy{y}{'e' if v['estimate'] else ''}", f"{y}년{' 증권사 전망' if v['estimate'] else ''}", row(v) or None)
    for q, v in sorted((d.get("quarters") or {}).items()):
        f.put(f"q{q[2:4]}{q[5:]}{'e' if v['estimate'] else ''}", f"{q} 분기{' 증권사 전망' if v['estimate'] else ''}", row(v) or None)


# ------------------------------------------------------------------ 미국
def us_stock(s: dict) -> dict:
    f = Facts()
    f.put("price", f"현재가({(s.get('price_time') or '')[:10]})", s["price"], usd)
    f.put("mcap", "시가총액", s["mcap_usd"], usd_big)
    fp, per = s.get("fwd_per"), s.get("per")
    f.put("fper", "다음 사업연도 예상 이익 기준 PER", fp, lambda v: times(v) if v > 0 else "적자 예상")   # '내년'이라고 쓰면 해가 바뀔 때 틀린다
    f.put("per", "최근 실적 기준 PER", per, lambda v: times(v) if v > 0 else "적자")
    f.put("pbr", "PBR", s.get("pbr"), times)
    f.put("roe", "ROE", s.get("roe"), lambda v: f"{v:.1f}%")
    f.put("margin", "영업이익률", s.get("margin"), lambda v: f"{v:.1f}%")
    f.put("sales_q", "최근 분기 매출 1년 전 대비", x100(s.get("q_rev_g")), sg)
    f.put("op_q", "최근 분기 이익 1년 전 대비", x100(s.get("q_g")), sg)
    f.put("sales_next", f"다음 사업연도 매출 증가율 전망(애널리스트 {s.get('n_est')}명)", x100(s.get("fwd_rev_g")), sg)
    f.put("eps_next", "다음 사업연도 주당순이익 증가율 전망", x100(s.get("fwd_eps_g")), sg)
    f.put("rev", "다음 사업연도 이익 추정치 3개월 변화", x100(s.get("rev90")), lambda v: f"{v:+.1f}%")
    f.put("fcf", "잉여현금흐름 수익률(시총 대비)", x100(s.get("fcfy")), lambda v: f"{v:.1f}%")
    f.put("debt", "부채비율", s.get("debt_ratio"), lambda v: f"{v:.0f}%")
    f.put("target", f"증권사 평균 목표가({s.get('cons_date')})", s.get("consensus"),
          lambda v: f"{usd(v)}, 현재가 대비 {sg((v / s['price'] - 1) * 100)}")
    common(f, s)
    return {"code": s["code"], "name": s["name"], "market": "US", "exchange": s["exchange"], "sector": s["sector"],
            "price": s["price"], "shares": s["mcap_usd"] / s["price"] if s["price"] else None,
            "mcap_usd": s["mcap_usd"], "pick": s["pick"], "rev": s.get("rev90"), "ret_3m": s.get("ret_3m"),
            "profit": bool(fp and fp > 0 and per and per > 0 and not s.get("loss")), "gate": s.get("pre_gate"), "group": None,
            "about": f"{s.get('industry') or ''} — {s.get('summary') or ''}", "eng": s.get("eng"),
            "warnings": (s.get("thesis") or {}).get("risks") or [], "facts": f}


def us_detail(st: dict, d: dict) -> None:
    f = st["facts"]
    if d.get("fin_cur") != "USD":
        return
    rows = []
    for v in reversed((d.get("fin") or [])[-4:]):
        if rows and (v.get("revenue") or 0) * 10 < (rows[0].get("revenue") or 0):
            continue   # 공시 항목 이름이 바뀐 해는 매출이 일부만 잡힌다(아겐스 2022~2023년은 1억 달러도 안 되게 나온다)
        rows.insert(0, v)
    for v in rows:
        f.put(f"fy{v['year']}", f"{v['year']} 사업연도({v.get('end')} 마감)", ", ".join(
            f"{n} {usd_big(v[k])}" for k, n in (("revenue", "매출"), ("op", "영업이익"), ("ni_parent", "순이익"), ("ocf", "영업현금흐름"), ("capex", "설비투자"))
            if v.get(k) is not None) or None)


# ------------------------------------------------------------------ 시장 상황
def market(latest: dict, us: dict) -> Facts:
    m, f = latest["meta"], Facts()
    for key, name in (("KOSPI", "코스피"), ("SPX", "S&P500")):
        rows = ((m.get("index_series") or {}).get(key) or {}).get("rows") or []
        if len(rows) < 130:
            continue
        last = rows[-1][1]
        ma = sum(r[1] for r in rows[-120:]) / 120
        f.put(key.lower(), f"{name}({rows[-1][0]})", last, lambda v, rows=rows, last=last, ma=ma: (
            f"{v:,.1f}, 1개월 {sg((last / rows[-22][1] - 1) * 100)}, 3개월 {sg((last / rows[-64][1] - 1) * 100)}, "
            f"1년 {sg((last / rows[0][1] - 1) * 100)}, 120일 평균보다 {sg((last / ma - 1) * 100)}"))
    for key, v in (m.get("macro") or {}).items():
        if v.get("value") is not None:
            f.put(key, f"{v['label']}({v.get('date')})", v, lambda v: f"{v['value']}%" + (f", 3개월 동안 {v['chg_3m']:+.2f}%p" if v.get("chg_3m") is not None else ""))
    f.put("usdkrw", "원/달러 환율", (us.get("fx") or {}).get("usdkrw"), lambda v: f"{v:,.0f}원")
    return f


def load(src: Source) -> tuple[dict[str, dict], dict]:
    """종목코드 → 종목, 그리고 이번 자료의 기준(시각·지수·시장 상황)"""
    latest, us = src.read("latest.json"), src.read("us.json")
    m = latest["meta"]
    stocks = {s["code"]: kr_stock(s, m["price_as_of"]) for s in latest["stocks"] if s["price"]}
    stocks.update({s["code"]: us_stock(s) for s in us["stocks"] if s["price"] and not s.get("extra")})   # extra = 초고위험형 표 때문에 받아 둔 작은 회사
    bench = {}
    for mk, key, name in (("KR", "KOSPI", "코스피"), ("US", "SPX", "S&P500")):
        rows = ((m.get("index_series") or {}).get(key) or {}).get("rows") or []
        if rows:
            bench[mk] = {"name": name, "date": rows[-1][0], "value": rows[-1][1]}
    return stocks, {"data_at": m["generated_at"], "bench": bench, "market": market(latest, us)}


def add_detail(src: Source, st: dict) -> None:
    """깊게 조사할 종목만 상세 파일(연간·분기 실적)을 더 읽는다."""
    if st["market"] == "KR":
        kr_detail(st, src.read(f"stock/{st['code']}.json"))
    else:
        us_detail(st, src.read(f"us/{st['code']}.json"))
