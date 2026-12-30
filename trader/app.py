"""명령: plan(주문표만) · run(한 번 실행) · auto(모의투자 자동) · status(지금 상태)

- 모의투자(demo): run·auto 가 주문까지 알아서 낸다.
- 실전투자(real): run 만 된다. 주문표를 보여 주고, 화면에 나온 문장을 그대로 입력해야 주문한다. auto 는 거부한다.
- 이 폴더에 STOP 이라는 파일을 만들면 어떤 주문도 내지 않는다.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path

from . import plan as P
from .broker import Kiwoom, Rejected, Unknown
from .plan import KST, Stop

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
BENCH = "069500"            # KODEX 200 — 코스피200과 비교용


def now_kst() -> datetime:
    return datetime.now(KST)


class Book:
    """이 프로그램이 산 수량·마지막 교체일·자산 기록. 이 PC에만 저장한다(인터넷에 올리지 않음)."""

    def __init__(self, mode: str, folder: Path = DATA):
        folder.mkdir(parents=True, exist_ok=True)
        self.f, self.csv, self.logf = folder / f"{mode}.json", folder / f"{mode}_자산.csv", folder / f"{mode}_기록.txt"
        self.s = json.loads(self.f.read_text(encoding="utf-8")) if self.f.exists() else {"own": {}}

    def save(self) -> None:
        t = self.f.with_suffix(".tmp")
        t.write_text(json.dumps(self.s, ensure_ascii=False, indent=1), encoding="utf-8")
        t.replace(self.f)

    def say(self, msg: str) -> None:
        print(msg, flush=True)
        with self.logf.open("a", encoding="utf-8") as f:
            f.write(f"{now_kst():%Y-%m-%d %H:%M:%S} {msg}\n")

    def snapshot(self, day: str, total: float, bench: float | None) -> None:
        rows = list(csv.reader(self.csv.open(encoding="utf-8-sig"))) if self.csv.exists() else [["날짜", "총자산(원)", "KODEX200"]]
        rows = [r for r in rows if r and r[0] != day] + [[day, f"{total:.0f}", f"{bench or 0:.0f}"]]
        with self.csv.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(rows)


def load_cfg(path: Path = HERE / "settings.toml") -> dict:
    c = tomllib.loads(path.read_text(encoding="utf-8"))
    if c["mode"] not in ("demo", "real") or c["us"] not in ("cash", "spread") or c["rebalance"] not in ("monthly", "daily"):
        raise Stop("settings.toml 의 mode · us · rebalance 값을 확인하세요.")
    for k in ("budget", "band_pct", "min_order", "max_buy_per_day", "max_price_gap_pct", "loss_stop_pct", "max_data_age_days"):
        if not isinstance(c.get(k), (int, float)) or c[k] <= 0:
            raise Stop(f"settings.toml 의 {k} 는 0보다 큰 숫자여야 합니다.")
    return c


def fetch_site(url: str) -> dict:
    import requests
    try:
        r = requests.get(url, timeout=20, headers={"Cache-Control": "no-cache"})
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001
        raise Stop(f"사이트 자료를 받지 못했습니다({type(e).__name__}). 인터넷 연결을 확인하세요.") from e


def table(orders: list[P.Order]) -> str:
    out = []
    for o in orders:
        out.append(f"  {'매수' if o.side == 'buy' else '매도'}  {o.name} ({o.code})  {o.qty:,}주 × {o.price:,}원 = {o.amount:,}원  · {o.why}")
    return "\n".join(out) or "  낼 주문이 없습니다."


def prepare(bk, book: Book, cfg: dict, pf: dict, now: datetime) -> dict:
    """계좌·시세를 읽어 주문표를 만든다(주문은 내지 않음)."""
    at = P.check_fresh(pf, now, cfg["max_data_age_days"])
    targets, over, cash_w = P.read_targets(pf, cfg["us"])
    if not targets:
        raise Stop("사이트에 살 국내 종목이 없습니다.")
    total, hold = bk.account()
    if total <= 0:
        raise Stop("계좌 자산이 0원으로 나옵니다. 모의투자 신청이나 입금을 확인하세요.")
    qty = {h.code: h.qty for h in hold}
    settle(book, qty)
    own = {c: min(n, qty.get(c, 0)) for c, n in book.s["own"].items()}      # 직접 팔았으면 그만큼 줄인다
    book.s["own"] = {c: n for c, n in own.items() if n > 0}
    quotes = bk.quotes([t.code for t in targets] + list(own) + [BENCH])
    pot = min(total, cfg["budget"])
    orders, notes = P.build(targets, book.s["own"], hold, quotes, pot, cfg)
    return {"at": at, "targets": targets, "over": over, "cash_w": cash_w, "total": total, "hold": hold, "quotes": quotes, "pot": pot, "orders": orders, "notes": notes}


def market_open(quotes: dict, now: datetime) -> str | None:
    """주문해도 되는 때인가. 안 되면 이유."""
    hm = now.strftime("%H:%M")
    if now.weekday() >= 5:
        return "주말에는 주문할 수 없습니다."
    if not "09:02" <= hm <= "15:15":
        return "주문은 거래일 09:02~15:15 에만 냅니다."
    days = [q.day for q in quotes.values() if q.day]
    if days and max(days) != now.strftime("%Y%m%d"):
        return "오늘은 휴장일로 보입니다(시세 날짜가 오늘이 아님)."
    return None


def work(bk, orders: list[P.Order], cfg: dict, say, rounds: int = 3, wait: int = 40, sleep=time.sleep) -> bool:
    """지정가로 내고, 남으면 취소한 뒤 새 호가로 다시. 끝까지 문제없으면 True."""
    left = {o.code: o for o in orders}
    bad = 0
    for k in range(rounds):
        if not left:
            break
        if k:
            q = bk.quotes(list(left))
            fresh = {}
            for c, o in left.items():
                px = (q[c].ask if o.side == "buy" else q[c].bid) if c in q else 0
                lim = o.price * (1 + cfg["max_price_gap_pct"] / 100) if o.side == "buy" else o.price * (1 - cfg["max_price_gap_pct"] / 100)
                if px <= 0 or (px > lim if o.side == "buy" else px < lim):
                    say(f"  {o.name}: 가격이 많이 움직여 남은 {o.qty:,}주는 이번에 주문하지 않습니다.")
                    continue
                fresh[c] = P.Order(o.side, c, o.name, o.qty, P.to_tick(px, up=o.side == "buy"), o.why)
            left = fresh
        sent = {}
        for c, o in left.items():
            if stopped():
                say("STOP 파일이 있어 멈춥니다.")
                return False
            try:
                sent[bk.order(o.side, c, o.qty, o.price)] = o
                bad = 0
            except Rejected as e:
                bad += 1
                say(f"  {o.name}: 키움이 주문을 받지 않았습니다 — {e}")
                if bad >= 2:
                    say("두 번 잇달아 거절돼 나머지 주문을 멈춥니다.")
                    break
        opened = {}
        for _ in range(max(1, wait // 5)):
            sleep(5)
            opened = {n: x for n, x in bk.open_orders().items() if n in sent}
            if not opened:
                break
        left = {}
        for n, x in opened.items():
            o = sent[n]
            try:
                bk.cancel(n, o.code)
                left[o.code] = P.Order(o.side, o.code, o.name, x["left"], o.price, o.why)
            except Rejected:
                pass                                       # 그새 체결됐거나 취소할 것이 없음
        if bad >= 2:
            return False
    for o in left.values():
        say(f"  {o.name}: {o.qty:,}주가 체결되지 않아 취소했습니다.")
    return True


def stopped() -> bool:
    return any((d / n).exists() for d in (HERE, HERE.parent) for n in ("STOP", "STOP.txt"))


def settle(book: Book, after: dict[str, int]) -> None:
    """주문 앞뒤의 보유 수량 차이로 '이 프로그램이 산 수량'을 고친다.
    주문 직전에 적어 둔 pending 을 쓰므로, 중간에 인터넷이 끊기거나 PC가 꺼져도 다음 실행 때 이어서 맞춘다."""
    p, own = book.s.pop("pending", None), book.s["own"]
    if not p:
        return
    for c in p["codes"]:
        n = own.get(c, 0) + after.get(c, 0) - p["before"].get(c, 0)
        own[c] = max(0, min(n, after.get(c, 0)))
        if not own[c]:
            own.pop(c)
    book.save()


def once(bk, book: Book, cfg: dict, pf: dict, now: datetime, ask=None, force: bool = False, sleep=time.sleep) -> str:
    """하루치 일. 돌려주는 값: ordered | nothing | later | off"""
    say = book.say
    if stopped():
        say("STOP 파일이 있어 주문하지 않습니다. 다시 하려면 파일을 지우세요.")
        return "off"
    p = prepare(bk, book, cfg, pf, now)
    s = book.s
    s.setdefault("start", {"day": now.strftime("%Y-%m-%d"), "total": p["total"], "bench": getattr(p["quotes"].get(BENCH), "price", None)})
    s["peak"] = max(s.get("peak", 0), p["total"])
    book.save()
    why = market_open(p["quotes"], now)
    if why:
        say(why)
        return "off"
    if not force and not P.due(s, now, cfg["rebalance"]):
        say("이번 달 교체는 이미 마쳤습니다. 다음 달 첫 거래일에 다시 봅니다." if cfg["rebalance"] == "monthly" else "오늘은 이미 확인했습니다.")
        return "later"
    sells = [o for o in p["orders"] if o.side == "sell"]
    buys = [o for o in p["orders"] if o.side == "buy"]
    if p["total"] < s["peak"] * (1 - cfg["loss_stop_pct"] / 100) and buys:
        say(f"자산이 가장 많았을 때보다 {cfg['loss_stop_pct']}% 넘게 줄어 새로 사지 않습니다. 계속하려면 settings.toml 의 loss_stop_pct 를 직접 바꾸세요.")
        buys = []
    spent = s.get("bought", {}).get(now.strftime("%Y-%m-%d"), 0)
    est = bk.cash() + sum(o.amount * (1 - P.FEE - P.TAX) for o in sells)
    fit, notes = P.fit_cash(buys, est, cfg["max_buy_per_day"] - spent)
    show = sells + fit
    say(f"[주문표] 사이트 자료 {p['at']} · 굴리는 금액 {p['pot']:,.0f}원 · 현금으로 둘 몫 {p['cash_w'] * 100:.0f}%")
    say(table(show))
    for n in p["notes"] + notes:
        say("  · " + n)
    if p["over"]:
        say("  · 해외 종목은 이 프로그램이 사지 않습니다: " + ", ".join(p["over"]))
    if show and cfg["mode"] == "real":
        phrase = f"실전주문 {len(show)}건"
        say(f"실제 돈으로 나가는 주문입니다. 매수 {sum(o.amount for o in fit):,}원 · 매도 {sum(o.amount for o in sells):,}원")
        if ask is None or ask(f"주문하려면 '{phrase}' 라고 그대로 입력하세요(그냥 Enter = 취소): ").strip() != phrase:
            say("취소했습니다. 주문은 나가지 않았습니다.")
            return "nothing"
    ok = True
    if show:
        before = {h.code: h.qty for h in p["hold"]}
        s["pending"] = {"before": {o.code: before.get(o.code, 0) for o in show}, "codes": sorted({o.code for o in show})}
        book.save()
        try:
            ok = work(bk, sells, cfg, say, sleep=sleep)
            if ok and fit:
                fit, notes = P.fit_cash(fit, bk.cash(), cfg["max_buy_per_day"] - spent)     # 실제로 들어온 현금으로 다시
                for n in notes:
                    say("  · " + n)
                ok = work(bk, fit, cfg, say, sleep=sleep)
        except (Unknown, Stop) as e:
            say(f"멈춥니다. {e} 주문이 들어갔는지 확실하지 않으니 영웅문(또는 모의투자 화면)에서 확인하세요.")
            ok = False
        try:
            total, hold = bk.account()
        except Stop as e:
            say(f"계좌를 다시 읽지 못했습니다({e}). 다음 실행 때 산 수량을 맞춥니다.")
            return "ordered"
        after = {h.code: h.qty for h in hold}
        settle(book, after)
        got = sum(max(0, after.get(o.code, 0) - before.get(o.code, 0)) * o.price for o in fit)
        s["bought"] = {now.strftime("%Y-%m-%d"): spent + got}
        say(f"끝. 산 금액 약 {got:,}원 · 총자산 {total:,.0f}원")
    if ok:
        s["last_month"], s["last_day"] = now.strftime("%Y-%m"), now.strftime("%Y-%m-%d")
    book.save()
    return "ordered" if show else "nothing"


def status(bk, book: Book, cfg: dict, pf: dict | None) -> None:
    total, hold = bk.account()
    st = book.s.get("start")
    print(f"총자산 {total:,.0f}원" + (f" · {st['day']}부터 {(total / st['total'] - 1) * 100:+.1f}%" if st and st.get("total") else ""))
    q = bk.quotes([BENCH]).get(BENCH)
    if st and st.get("bench") and q:
        print(f"같은 기간 코스피200(KODEX 200) {(q.price / st['bench'] - 1) * 100:+.1f}%")
    want = {t.code: t.weight for t in P.read_targets(pf, cfg["us"])[0]} if pf else {}
    pot = min(total, cfg["budget"])
    for h in sorted(hold, key=lambda x: -x.qty * x.price):
        mine = book.s["own"].get(h.code, 0)
        tail = f" · 목표 {want[h.code] * 100:.1f}% / 지금 {mine * h.price / pot * 100:.1f}%" if h.code in want else (" · 추천에서 빠짐" if mine else " · 직접 산 종목(건드리지 않음)")
        print(f"  {h.name} {h.qty:,}주 · {(h.price / h.avg - 1) * 100 if h.avg else 0:+.1f}%{tail}")
    if not hold:
        print("  보유 종목이 없습니다.")


def dry_plan(cfg: dict, pf: dict, cash: float) -> None:
    """키움 키 없이: 사이트 가격으로 '지금 새로 시작하면' 주문표"""
    at = P.check_fresh(pf, now_kst(), 30)
    targets, over, cash_w = P.read_targets(pf, cfg["us"])
    quotes = {t.code: P.Quote(t.code, t.name, t.ref_price or 0, t.ref_price or 0, t.ref_price or 0) for t in targets}
    orders, notes = P.build(targets, {}, [], quotes, cash, cfg)
    print(f"[연습용 주문표] 사이트 자료 {at} · {cash:,.0f}원으로 새로 시작할 때 (주문은 나가지 않습니다)")
    print(table(orders))
    for n in notes:
        print("  · " + n)
    if over:
        print("  · 해외 종목은 이 프로그램이 사지 않습니다: " + ", ".join(over))
    print(f"  합계 {sum(o.amount for o in orders):,}원 · 현금으로 둘 몫 {cash_w * 100:.0f}%")


def auto(bk, book: Book, cfg: dict) -> None:
    """모의투자 자동: PC가 켜져 있는 동안 거래일마다 확인하고, 바꿀 날이면 주문한다."""
    say = book.say
    say("모의투자 자동매매를 시작합니다. 이 창을 켜 두면 됩니다. 끄려면 Ctrl+C.")
    done = snap = err_at = ""
    while True:
        now = now_kst()
        day, hm = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
        try:
            if now.weekday() < 5 and "09:05" <= hm <= "15:00" and done != day and err_at != now.strftime("%Y-%m-%d %H"):
                r = once(bk, book, cfg, fetch_site(cfg["site"]), now)
                done = day
                say({"ordered": "오늘 할 일을 마쳤습니다.", "nothing": "오늘은 바꿀 것이 없습니다."}.get(r, "내일 다시 확인합니다."))
            if now.weekday() < 5 and hm >= "15:40" and snap != day:
                q = bk.quotes([BENCH]).get(BENCH)
                if q and (not q.day or q.day == now.strftime("%Y%m%d")):
                    book.snapshot(day, bk.account()[0], q.price)
                snap = day
        except Stop as e:
            say(f"멈춤: {e} (한 시간 뒤 다시 해 봅니다)")
            err_at = now.strftime("%Y-%m-%d %H")
            snap = day if hm >= "15:40" else snap
        time.sleep(30)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="trader", description="사이트 포트폴리오대로 키움에서 사고팔기")
    ap.add_argument("cmd", choices=["plan", "run", "auto", "status"])
    ap.add_argument("--cash", type=float, default=0, help="plan: 키움 키 없이 이 금액으로 연습용 주문표만 보기")
    ap.add_argument("--now", action="store_true", help="run: 이번 달에 이미 바꿨어도 다시 비교")
    a = ap.parse_args(argv)
    try:
        cfg = load_cfg()
        pf = fetch_site(cfg["site"]) if a.cmd != "auto" else None
        if a.cmd == "plan" and a.cash:
            dry_plan(cfg, pf, a.cash)
            return 0
        if a.cmd == "auto" and cfg["mode"] != "demo":
            raise Stop("실전투자에서는 자동 실행을 쓸 수 없습니다. run 으로 주문표를 보고 직접 승인하세요.")
        bk, book = Kiwoom(cfg["mode"]), Book(cfg["mode"])
        print("계좌:", "모의투자(가상 돈)" if cfg["mode"] == "demo" else "실전투자(실제 돈)")
        if a.cmd == "plan":
            p = prepare(bk, book, cfg, pf, now_kst())
            print(f"[주문표] 사이트 자료 {p['at']} · 굴리는 금액 {p['pot']:,.0f}원 (주문은 나가지 않습니다)")
            print(table(p["orders"]))
            for n in p["notes"]:
                print("  · " + n)
        elif a.cmd == "status":
            status(bk, book, cfg, pf)
        elif a.cmd == "run":
            once(bk, book, cfg, pf, now_kst(), ask=input, force=a.now)
        else:
            auto(bk, book, cfg)
        return 0
    except Stop as e:
        print(f"멈춤: {e}")
        return 1
    except KeyboardInterrupt:
        print("\n끝냈습니다.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
