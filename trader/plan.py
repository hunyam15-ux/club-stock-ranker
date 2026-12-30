"""주문표 만들기 — 계산만 하고 아무것도 주문하지 않는다(네트워크 없음)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
FEE, TAX = 0.00015, 0.0020        # 수수료·거래세 어림값(현금이 모자라지 않게 넉넉히 잡는 데만 쓴다)


@dataclass(frozen=True)
class Target:
    code: str
    name: str
    weight: float          # 굴리는 돈 전체에서 차지할 비율(0~1)
    ref_price: float | None


@dataclass(frozen=True)
class Holding:
    code: str
    name: str
    qty: int
    sellable: int
    price: float
    avg: float


@dataclass(frozen=True)
class Quote:
    code: str
    name: str
    price: float
    ask: float             # 가장 싸게 살 수 있는 값(0 = 파는 사람 없음)
    bid: float             # 가장 비싸게 팔 수 있는 값(0 = 사는 사람 없음)
    day: str = ""          # YYYYMMDD


@dataclass(frozen=True)
class Order:
    side: str              # buy | sell
    code: str
    name: str
    qty: int
    price: int             # 지정가
    why: str

    @property
    def amount(self) -> int:
        return self.qty * self.price


class Stop(Exception):
    """주문하면 안 되는 상태. 메시지를 그대로 보여 주고 멈춘다."""


def tick(price: float) -> int:
    """한국거래소 호가 단위"""
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if price < lim:
            return t
    return 1000


def to_tick(price: float, up: bool) -> int:
    t = tick(price)
    return int((math.ceil(price / t - 1e-9) if up else math.floor(price / t + 1e-9)) * t)


def _norm(name: str) -> str:
    return re.sub(r"[\s()\-_.&·]|보통주|주식회사", "", name or "").upper()


def same_company(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    return not a or not b or a[:4] == b[:4] or a in b or b in a


def check_fresh(pf: dict, now: datetime, max_days: int) -> str:
    """사이트 자료가 오래됐으면 멈춘다. 만든 시각을 돌려준다."""
    at = str(pf.get("generated_at") or "")
    try:
        t = datetime.strptime(at[:16], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    except ValueError:
        raise Stop("사이트 자료에 만든 시각이 없어 믿을 수 없습니다.") from None
    if now - t > timedelta(days=max_days):
        raise Stop(f"사이트 자료가 오래됐습니다({at}). 사이트가 다시 갱신된 뒤 실행하세요.")
    if t - now > timedelta(hours=1):
        raise Stop(f"사이트 자료의 시각이 미래입니다({at}). PC 시계를 확인하세요.")
    return at


def read_targets(pf: dict, us: str = "cash") -> tuple[list[Target], list[str], float]:
    """사이트 portfolio.json → (국내 목표, 직접 사야 하는 해외 종목 이름, 현금으로 둘 비율)"""
    kr, over = [], []
    for s in pf.get("stocks") or []:
        w = float(s.get("weight_pct") or 0)
        if w <= 0:
            continue
        if s.get("market") == "US" or not re.fullmatch(r"\d[0-9A-Z]{5}", str(s.get("code"))):
            over.append(f"{s.get('name')} {w:.1f}%")
        else:
            kr.append(Target(str(s["code"]), s.get("name") or s["code"], w / 100, s.get("price")))
    tot = sum(t.weight for t in kr)
    if tot > 1.0001:
        raise Stop(f"사이트 비중 합이 100%를 넘습니다({tot * 100:.1f}%).")
    if us == "spread" and kr and over:
        full = tot + sum(float(x.rsplit(" ", 1)[1].rstrip("%")) for x in over) / 100
        kr = [Target(t.code, t.name, t.weight * full / tot, t.ref_price) for t in kr]
        tot = full
    return kr, over, 1 - tot


def build(targets: list[Target], own: dict[str, int], holdings: list[Holding], quotes: dict[str, Quote], pot: float, cfg: dict) -> tuple[list[Order], list[str]]:
    """목표와 '이 프로그램이 산 수량(own)'을 비교해 주문표를 만든다. 직접 산 주식은 건드리지 않는다.
    매도가 앞, 매수는 비중이 큰 것부터. 살 돈이 되는지는 fit_cash 가 따로 본다."""
    orders, notes = [], []
    want = {t.code: t for t in targets}
    hold = {h.code: h for h in holdings}
    gap = cfg["max_price_gap_pct"] / 100
    band = max(cfg["band_pct"] / 100 * pot, cfg["min_order"])

    def quote(code, name):
        q = quotes.get(code)
        if not q or q.price <= 0:
            notes.append(f"{name}: 시세를 받지 못해 건너뜁니다.")
            return None
        return q

    for code, mine in own.items():
        h = hold.get(code)
        if mine <= 0 or not h:
            continue
        q = quote(code, h.name)
        if not q:
            continue
        t, can = want.get(code), min(mine, h.sellable)
        if t:
            over = mine - math.floor(pot * t.weight / q.price)
            if over * q.price < band:
                continue
            qty, why = min(over, can), "목표 비중보다 많음"
        else:
            qty, why = can, "추천에서 빠짐"
        if qty <= 0:
            continue
        if q.bid <= 0:
            notes.append(f"{h.name}: 사려는 사람이 없어(하한가·거래정지) 팔 수 없습니다.")
            continue
        px = max(to_tick(q.bid, up=False), to_tick(q.price * (1 - gap), up=True))
        orders.append(Order("sell", code, h.name, int(qty), px, why))

    for t in sorted(targets, key=lambda x: -x.weight):
        q = quote(t.code, t.name)
        if not q:
            continue
        if not same_company(t.name, q.name):
            notes.append(f"{t.name}: 키움에서는 '{q.name}'(으)로 나와 건너뜁니다. 종목코드를 확인하세요.")
            continue
        if t.ref_price and abs(q.price / t.ref_price - 1) > 0.35:
            notes.append(f"{t.name}: 사이트 가격({t.ref_price:,.0f}원)과 지금 가격({q.price:,.0f}원)이 너무 달라 건너뜁니다(액면분할·거래정지 확인).")
            continue
        mine = min(own.get(t.code, 0), hold[t.code].qty if t.code in hold else 0)
        need = pot * t.weight - mine * q.price
        if need < (band if mine else cfg["min_order"]):
            continue
        if q.ask <= 0:
            notes.append(f"{t.name}: 팔려는 사람이 없어(상한가·거래정지) 살 수 없습니다.")
            continue
        px = min(to_tick(q.ask, up=True), to_tick(q.price * (1 + gap), up=False))
        qty = math.floor(need / px)
        if qty <= 0:
            notes.append(f"{t.name}: 한 주({px:,}원)가 배정 금액({need:,.0f}원)보다 비싸 살 수 없습니다.")
            continue
        orders.append(Order("buy", t.code, t.name, qty, px, f"목표 {t.weight * 100:.1f}%"))
    return orders, notes


def fit_cash(buys: list[Order], cash: float, day_left: float) -> tuple[list[Order], list[str]]:
    """가진 현금과 하루 매수 한도 안으로 줄인다. 미수가 생기지 않게 수수료까지 빼고 계산한다."""
    left, out, notes = min(cash, day_left), [], []
    for o in buys:
        qty = min(o.qty, math.floor(left / (o.price * (1 + FEE))))
        if qty <= 0:
            notes.append(f"{o.name}: 남은 현금(또는 하루 한도)이 모자라 이번에는 사지 않습니다.")
            continue
        if qty < o.qty:
            notes.append(f"{o.name}: 현금(또는 하루 한도)에 맞춰 {o.qty:,}주 → {qty:,}주로 줄였습니다.")
        out.append(Order(o.side, o.code, o.name, qty, o.price, o.why))
        left -= qty * o.price * (1 + FEE)
    return out, notes


def due(state: dict, now: datetime, how: str) -> bool:
    """오늘 바꿔 담을 날인가. monthly 는 그 달에 처음 켜진 거래일 한 번."""
    if how == "daily":
        return state.get("last_day") != now.strftime("%Y-%m-%d")
    return state.get("last_month") != now.strftime("%Y-%m")
