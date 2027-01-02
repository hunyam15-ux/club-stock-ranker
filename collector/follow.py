"""세 포트폴리오를 1억 원씩으로 그대로 따라 샀다면 지금 얼마인가 (2027-01-02 사용자 요청)
→ site/data/follow.json(기본형), follow_aggr.json(고수익형), follow_hot.json(초고수익형)

백테스트가 아니다. 갱신 때마다 그날 사이트에 나온 목록을 적어 두고, 그 뒤에 처음 열리는 장의 시가에 산 것으로 장부를 이어 쓴다.
- 2027-01-01에 1억 원을 넣고 시작한다. 첫 거래일은 2027-01-04.
- 사이트에 나온 시각보다 뒤에 열린 장에서만 사고판다. 그날 알 수 없던 것으로 사지 않는다.
- 담긴 종목이 바뀌거나 비중이 BAND %p 넘게 벌어지면 그 시장의 종목을 새 비중에 맞춘다. 1%p 안 되는 차이는 그대로 둔다.
- 고수익형(aggr_want): 나스닥100 2배 몫은 QLD 로 산다. 200일 규칙이 '현금'이면 사지 않는다. 나머지는 기본형과 같은 종목.
- 초고수익형(hot_want): 화면에 적힌 규칙대로 한다. 매주 마지막 장의 종가로 확인해 종목이 바뀔 때만 비중을 맞추고, 산 값보다 20% 낮은 종가가 나오면 다음 장에 판다.
- 한 주 단위로만 산다. 수수료와 밀리는 가격, 국내 거래세를 뺀다. 배당, 채권·현금의 이자, 양도세는 넣지 않는다.
- 견주는 지수(코스피, 나스닥)도 첫 거래일 시가에서 잰다. 지수 자체의 등락이고 환율은 넣지 않는다.
- 지난 기록(nav, trades)은 고치지 않는다. 같은 날 미국 장까지 끝나면 그날 줄만 채워진다.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import aipicks, hot
from .backtest import tax_rate
from .util import log

START, CAPITAL, BAND, MIN_TRADE = "2027-01-01", 100_000_000, 5.0, 1.0
TZ = {"KR": ZoneInfo("Asia/Seoul"), "US": ZoneInfo("America/New_York")}
OPEN, CLOSE = {"KR": time(9, 0), "US": time(9, 30)}, {"KR": time(15, 40), "US": time(16, 10)}
INDEX = {"KR": "KOSPI", "US": "NASDAQ"}
COST = {"KR": 0.00015 + 0.001, "US": 0.0015}        # 매수·매도 각각
FIRST = datetime(2027, 1, 4, 9, 0, tzinfo=TZ["KR"])  # 처음 사는 장이 열리는 시각. 그 전에는 가진 종목이 없으므로 기본형을 고를 때 보유 가산을 주지 않는다(2027-01-02 사용자 결정)
PATIENCE = 5                                        # 시세를 못 받은 종목이 있으면 이만큼 밀릴 때까지 기다린다


def _at(m: str, d: str, t: time) -> datetime:
    return datetime.combine(datetime.fromisoformat(d).date(), t, TZ[m])


def new(band: float = BAND) -> dict:
    return {"start": START, "band": band, "capital": CAPITAL, "cash": float(CAPITAL), "fx": None, "pos": {}, "targets": [], "base": {}, "last": {},
            "done": {"KR": START, "US": START}, "nav": [{"d": START, "v": CAPITAL, "kospi": 0.0, "nasdaq": 0.0}], "trades": []}


def set_target(st: dict, at: datetime, want: list[dict]) -> None:
    """사이트에 새로 나온 기본형을 적는다. 앞의 것과 같으면 적지 않는다"""
    w = [{k: x.get(k) for k in ("code", "m", "rcode", "name", "w")} for x in want]
    if not st["targets"] or st["targets"][-1]["w"] != w:
        st["targets"].append({"at": at.isoformat(timespec="seconds"), "w": w})


def _won(st: dict, p: dict, px: float) -> float:
    return p["qty"] * px * (st["fx"] if p["m"] == "US" else 1)


def value(st: dict, px: dict | None = None) -> float:
    return st["cash"] + sum(_won(st, p, (px or {}).get(c, p["last"])) for c, p in st["pos"].items())


def _trade(st: dict, m: str, d: str, c: str, x: dict, n: float, px: float) -> None:
    """n 이 양수면 사고 음수면 판다"""
    fx = st["fx"] if m == "US" else 1
    gross = abs(n) * px * fx
    fee = gross * (COST[m] + (tax_rate(int(d[:4])) if m == "KR" and n < 0 else 0))
    p = st["pos"].setdefault(c, {"m": m, "rcode": x.get("rcode"), "name": x["name"], "qty": 0, "cost": 0.0, "last": px, "px": px})
    row = {"d": d, "code": c, "m": m, "name": p["name"], "side": "buy" if n > 0 else "sell", "qty": abs(n), "price": px, "won": round(gross)}
    if n > 0:
        st["cash"] -= gross + fee
        p["cost"] += gross + fee
        p["px"] = (p["qty"] * p["px"] + n * px) / (p["qty"] + n)      # 평균 산 값(그 나라 돈). 손절을 잴 때 쓴다
    else:
        part = p["cost"] * abs(n) / p["qty"]
        row["pnl"] = round(gross - fee - part)
        st["cash"] += gross - fee
        p["cost"] -= part
    p["qty"] += n
    if p["qty"] <= 1e-9:
        del st["pos"][c]
    st["trades"].append(row)


def _rebalance(st: dict, m: str, d: str, want: list[dict], opens: dict) -> None:
    T, total = {x["code"]: x for x in want if x["m"] == m}, value(st, opens)
    held = {c: p for c, p in st["pos"].items() if p["m"] == m}
    pct = lambda c: _won(st, held[c], opens.get(c, held[c]["last"])) / total * 100 if c in held else 0.0  # noqa: E731
    if set(T) == set(held) and all(x["w"] is None or abs(pct(c) - x["w"]) <= st.get("band", BAND) for c, x in T.items()):
        return
    fx, todo = st["fx"] if m == "US" else 1, []
    for c in {**held, **T}:
        if c not in opens or (c in T and T[c]["w"] is None):      # 거래정지이거나 시세가 없으면 사고팔 수 없다. w 가 None 이면 가진 만큼 그대로 둔다
            continue
        w = T[c]["w"] if c in T else 0
        if c in T and c in held and abs(pct(c) - w) < MIN_TRADE:
            continue
        have = held[c]["qty"] if c in held else 0
        n = (int(total * w / 100 / (opens[c] * fx)) if c in T else 0) - have
        if n:
            todo.append((n, c))
    for n, c in sorted(todo, key=lambda t: (t[0] > 0, -(T.get(t[1]) or {"w": 0})["w"])):      # 먼저 팔고, 비중 큰 것부터 산다
        if n > 0:
            n = min(n, int(st["cash"] / (opens[c] * fx * (1 + COST[m]))))
        if n:
            _trade(st, m, d, c, T.get(c) or held[c], n, opens[c])


def advance(st: dict, now: datetime, bars: dict[str, list], index: dict[str, list], fx: float | None) -> int:
    """now(자료를 모은 시각)까지 끝난 장을 차례로 반영한다. bars: {코드: 일봉}, index: {KOSPI/NASDAQ: 일봉}. 돌려주는 값은 반영한 장의 수"""
    todo = sorted(((_at(m, r[0], OPEN[m]), m, r) for m in TZ for r in index.get(INDEX[m]) or []
                   if r[0] > st["done"][m] and _at(m, r[0], CLOSE[m]) <= now), key=lambda t: t[0])
    if not todo:
        return 0
    st["fx"] = fx or st["fx"]
    need = {c for c in st["pos"]} | {x["code"] for t in st["targets"] for x in t["w"]}
    lost = sorted(c for c in need if not bars.get(c))
    if (lost and len(todo) <= PATIENCE) or not st["fx"]:
        log.warning("따라 하기 장부: 시세를 못 받아 다음 갱신에 이어 씀 %s", lost)
        return 0
    by = {c: {r[0]: r for r in bars[c]} for c in need if bars.get(c)}
    for c, p in st["pos"].items():         # 액면분할로 지난 가격이 바뀌었으면 주식 수도 같은 비율로 바꾼다
        old = by.get(c, {}).get(p.get("date"))
        if old and abs(p["last"] / old[4] - 1) > 0.01:
            p["qty"] *= p["last"] / old[4]
            p["px"] = p.get("px", p["last"]) * old[4] / p["last"]
            p["last"] = old[4]
    for at, m, r in todo:
        d, sym = r[0], INDEX[m]
        past = [t for t in st["targets"] if datetime.fromisoformat(t["at"]) < at]
        opens = {c: b[d][1] for c, b in by.items() if d in b and b[d][1]}
        if past:
            _rebalance(st, m, d, past[-1]["w"], opens)
        st["base"].setdefault(sym, r[1] or r[4])
        st["last"][sym] = r[4]
        for c, p in st["pos"].items():
            if p["m"] == m and d in by.get(c, {}):
                p["last"], p["date"] = by[c][d][4], d
        st["done"][m] = d
        ch = {k: round((st["last"][s] / st["base"][s] - 1) * 100, 3) if s in st["base"] else 0.0 for s, k in (("KOSPI", "kospi"), ("NASDAQ", "nasdaq"))}
        row = {"d": d, "v": round(value(st)), **ch}
        if st["nav"][-1]["d"] >= d:        # 미국 장은 같은 날 국내 장보다 늦게 끝난다
            st["nav"][-1] = {**row, "d": st["nav"][-1]["d"]}
        else:
            st["nav"].append(row)
    first = min(_at(m, st["done"][m], CLOSE[m]) for m in TZ)      # 두 시장 모두 이미 쓴 목록은 마지막 것만 남긴다(나머지는 깃 기록에 있다)
    used = [t for t in st["targets"] if datetime.fromisoformat(t["at"]) < first]
    st["targets"] = used[-1:] + st["targets"][len(used):]
    return len(todo)


def update(path: Path, now: datetime, published: datetime, want, get_bars, index: dict[str, list], fx: float | None, band: float = BAND) -> dict:
    """want: 살 목록, 또는 장부를 보고 목록을 정하는 함수. None 이면(해외 자료를 못 받은 날) 목록은 그대로 두고 값만 이어 쓴다. get_bars(코드, 시장, rcode) → 일봉"""
    st = json.loads(path.read_text(encoding="utf-8")) if path.exists() else new(band)
    names = {c: p for c, p in st["pos"].items()} | {x["code"]: x for t in st["targets"] for x in t["w"]}
    bars = {}
    for c, x in names.items():
        try:
            bars[c] = get_bars(c, x["m"], x.get("rcode"))
        except Exception as e:  # noqa: BLE001
            log.warning("따라 하기 %s 시세 실패: %s", c, e)
    n = advance(st, now, bars, index, fx)
    st["fx"] = st["fx"] or fx
    want = want(st) if callable(want) else want
    if want is not None:
        set_target(st, published, want)
    st["at"] = now.strftime("%Y-%m-%d %H:%M")
    path.write_text(json.dumps(st, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    log.info("따라 하기 %s: 장 %d개 반영 · %s원 (%+.2f%%)", path.stem, n, f"{st['nav'][-1]['v']:,}", (st["nav"][-1]["v"] / CAPITAL - 1) * 100)
    return st


# ------------------------------------------------------------------ 포트폴리오마다 살 목록
QLD = {"code": "QLD", "m": "US", "rcode": "QLD", "name": "나스닥100 2배(QLD)"}


def aggr_want(base: list[dict], aggr: dict | None) -> list[dict] | None:
    """고수익형: 나스닥100 2배(200일 규칙이 보유일 때만)와 기본형 종목을 정해진 몫으로. 신호를 못 받은 날은 None"""
    if not aggr or not base:
        return None
    W, tot = aggr["weights"], sum(x["w"] for x in base)
    out = [{**x, "w": round(x["w"] / tot * W["stocks"] * 100, 2)} for x in base]
    top = max(out, key=lambda x: x["w"])
    top["w"] = round(top["w"] + W["stocks"] * 100 - sum(x["w"] for x in out), 2)      # 반올림 때문에 합이 어긋나지 않게
    return [{**QLD, "w": round(W["ndx2r"] * 100, 2)}, *out] if aggr["signal"]["ndx"]["hold"] else out


def week_end(d: str, holidays: list[str]) -> bool:
    """그 주의 마지막 장인가"""
    x = date.fromisoformat(d)
    return all((x + timedelta(days=k)).isoformat() in holidays for k in range(1, 5 - x.weekday()))


def hot_want(h: dict | None):
    """초고수익형: 장부를 보고 다음에 살 목록을 정하는 함수를 돌려준다. 바꿀 것이 없으면 None. h: hot.current 의 결과"""
    def want(st: dict) -> list[dict] | None:
        if not h:
            return None
        rows, last = {x["code"]: x for x in h["rows"]}, h["last"]
        item = lambda c, w: {"code": c, "m": "US", "rcode": rows[c]["rcode"], "name": rows[c]["name"], "w": w}  # noqa: E731
        if not st["trades"]:                                   # 아직 사지 않았으면 지금 살 종목 그대로
            st["seen"] = st["check"] = last
            return [item(c, rows[c]["w"]) for c in h["buy"]]
        if last <= st["seen"] or st["done"]["US"] != last:     # 같은 종가로 두 번 정하지 않고, 장부가 그 종가까지 온 다음에 정한다
            return None
        st["seen"] = last
        stop = {c for c, p in st["pos"].items() if p["last"] <= p["px"] * (1 - hot.STOP)}
        late = (date.fromisoformat(last) - date.fromisoformat(st["check"])).days >= 7      # 마지막 장의 갱신을 놓친 주
        if week_end(last, h["holidays"]) or late:
            st["check"] = last
            rank = {c: x["rank"] for c, x in rows.items()}
            own = [c for c in st["pos"] if rank.get(c, 999) <= hot.KEEP and c not in stop]
            own += [c for c in [*h["buy"], *h["next"]] if c not in own and c not in stop][:len(hot.WEIGHTS) - len(own)]
            if set(own) == set(st["pos"]):
                return None
            own.sort(key=rank.get)
            part = lambda x: min(1, h["vcap"] / max(x["vol"], 1)) * (hot.HALF if (x.get("ai") or {}).get("label") == aipicks.WAIT else 1)  # noqa: E731
            return [item(c, round(s * 100 * part(rows[c]))) for c, s in zip(own, hot.WEIGHTS)]
        if stop:                                               # 손절한 종목만 팔고 나머지는 그대로. 빈자리는 다음 확인 때 채운다
            return [{"code": c, "m": p["m"], "rcode": p["rcode"], "name": p["name"], "w": None} for c, p in st["pos"].items() if c not in stop]
        return None
    return want
