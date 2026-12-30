"""단타·테마: 신호 정의(백테스트와 화면이 같은 함수를 쓴다) + 오늘의 테마 순위·후보.

매매법 4가지는 백테스트를 돌리기 전에 정했고, 결과를 보고 숫자를 고치지 않는다(2026-12-30).
- 거래량 돌파 : 5~20% 상승 · 20일 최고가 돌파 · 거래량 20일 평균의 3배 · 거래대금 100억↑ · 하루 범위의 위쪽 30%에서 마감
- 급등 뒤 눌림: 최근 2~5일 안에 10%↑ 급등(거래량 4배·거래대금 200억↑) 뒤 거래량이 절반 이하로 줄며 급등폭의 절반 위에서 버팀
- 급락 반등  : 5일에 20% 넘게 빠진 뒤 첫 양봉(거래대금 50억↑)
- 상한가 추격: 상한가(29%↑)로 마감한 종목을 다음 날 시가에
매수는 모두 '다음 날 시가', 매도는 손절 −5% / 익절 +10% / 3거래일째 종가 중 먼저 오는 것.
같은 날 손절·익절에 모두 닿으면 손절로 센다(보수적).
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import market
from .util import get, log, round_tick, session, to_num

SETUPS = {
    "breakout": {"name": "거래량 돌파", "desc": "20일 최고가를 평소 3배 거래량으로 뚫은 종목"},
    "pullback": {"name": "급등 뒤 눌림", "desc": "크게 오른 뒤 거래가 줄면서 쉬는 종목"},
    "bounce": {"name": "급락 반등", "desc": "5일에 20% 넘게 빠진 뒤 처음 오른 종목"},
    "limitup": {"name": "상한가 추격", "desc": "상한가로 마감한 종목을 다음 날 시가에 사기"},
}
STOP, TARGET, DAYS = 0.05, 0.10, 3
COMMISSION, SLIPPAGE = 0.00015, 0.002      # 편도. 장 초반 시장가라 일반 매매보다 슬리피지를 크게 잡는다


# ------------------------------------------------------------------ 배열 도우미
def shift(a: np.ndarray, k: int = 1) -> np.ndarray:
    out = np.zeros_like(a) if a.dtype == bool else np.full_like(a, np.nan)
    if k < a.shape[1]:
        out[:, k:] = a[:, :-k]
    return out


def rmean(a: np.ndarray, n: int) -> np.ndarray:
    """직전 n칸 평균(현재 포함). 하나라도 비면 NaN"""
    bad = np.isnan(a)
    cs = np.cumsum(np.where(bad, 0.0, a).astype(np.float64), axis=1)
    cb = np.cumsum(bad, axis=1)
    out = np.full(a.shape, np.nan, dtype=np.float32)
    out[:, n - 1:] = (cs[:, n - 1:] - np.concatenate([np.zeros((a.shape[0], 1)), cs[:, :-n]], axis=1)) / n
    miss = cb[:, n - 1:] - np.concatenate([np.zeros((a.shape[0], 1), dtype=cb.dtype), cb[:, :-n]], axis=1)
    out[:, n - 1:][miss > 0] = np.nan
    return out


def rmax(a: np.ndarray, n: int) -> np.ndarray:
    out = a.copy()
    for k in range(1, n):
        out = np.maximum(out, shift(a, k))
    return out


# ------------------------------------------------------------------ 신호
def features(O, H, L, C, V) -> dict[str, np.ndarray]:
    with np.errstate(all="ignore"):
        prev = shift(C)
        va20 = rmean(shift(V), 20)
        rng = H - L
        return {"prev": prev, "chg": C / prev - 1, "vr": V / va20, "tv": C * V, "hi20": rmax(shift(H), 20),
                "pos": np.where(rng > 0, (C - L) / np.where(rng > 0, rng, 1), 1.0), "ma5": rmean(C, 5), "ma20": rmean(C, 20),
                "r5": C / shift(C, 5) - 1, "va20": va20}


def signals(O, H, L, C, V, f: dict | None = None, min_price: float = 1000) -> dict[str, np.ndarray]:
    f = f or features(O, H, L, C, V)
    with np.errstate(all="ignore"):
        ok = (C >= min_price) & (V > 0) & (f["prev"] > 0) & (f["va20"] > 0)
        chg, vr, tv = f["chg"], f["vr"], f["tv"]
        brk = ok & (chg >= 0.05) & (chg <= 0.20) & (C > f["hi20"]) & (vr >= 3) & (tv >= 1e10) & (f["pos"] >= 0.7)
        lim = ok & (chg >= 0.29) & (tv >= 1e10)
        bnc = ok & (f["r5"] <= -0.20) & (C > O) & (tv >= 5e9)
        surge = ok & (chg >= 0.10) & (vr >= 4) & (tv >= 2e10)
        pb = np.zeros_like(ok)
        for k in range(2, 6):
            Cs, Os, Vs = shift(C, k), shift(O, k), shift(V, k)
            calm = np.ones_like(ok)
            for j in range(1, k):
                calm &= shift(C, j) <= Cs            # 급등일 뒤로 더 오르지 않음
            pb |= shift(surge, k) & calm & (C < Cs) & (C >= (Os + Cs) / 2) & (V <= 0.5 * Vs)
        pb &= ok & (C >= f["ma20"]) & (tv >= 3e9)
    return {"breakout": brk, "pullback": pb & ~shift(pb), "bounce": bnc & ~shift(bnc), "limitup": lim}


# ------------------------------------------------------------------ 매매 결과
def trades(ev_i, ev_t, O, H, L, C, V, stop=STOP, target=TARGET, days=DAYS):
    """신호(종목 i, 날짜 t)마다 다음 날 시가에 사서 규칙대로 팔았을 때. 아직 못 산/끝나지 않은 것은 exit=-1.
    반환: entry(가격), exit_day, exit_px, state(0=정상 1=못 삼 2=진행 중)"""
    n, T = len(ev_i), C.shape[1]
    e = ev_t + 1
    entry, xd, xp = np.full(n, np.nan), np.full(n, -1), np.full(n, np.nan)
    state = np.zeros(n, int)
    late = e >= T
    state[late] = 2
    ee = np.where(late, T - 1, e)
    op, base = O[ev_i, ee], C[ev_i, ev_t]
    cant = ~late & ((V[ev_i, ee] <= 0) | ~(op > 0) | (op >= base * 1.29))      # 거래정지·상한가 출발은 살 수 없음
    state[cant] = 1
    live = ~late & ~cant
    entry[live] = op[live]
    st, tg = entry * (1 - stop), entry * (1 + target)
    for k in range(days):
        d = ee + k
        go = live & (xd < 0)
        run = go & (d >= T)
        state[run] = 2
        live &= ~run
        go &= ~run
        if not go.any():
            break
        i, dd = ev_i, np.minimum(d, T - 1)
        o, h, l, c, v = O[i, dd], H[i, dd], L[i, dd], C[i, dd], V[i, dd]
        act = go & (v > 0)
        if k:
            a = act & (o <= st)
            xp[a], xd[a] = o[a], dd[a]
            act &= ~a
        a = act & (l <= st)
        xp[a], xd[a] = st[a], dd[a]
        act &= ~a
        if k:
            a = act & (o >= tg)
            xp[a], xd[a] = o[a], dd[a]
            act &= ~a
        a = act & (h >= tg)
        xp[a], xd[a] = tg[a], dd[a]
        act &= ~a
        if k == days - 1:
            xp[act], xd[act] = c[act], dd[act]
    for j in np.where(live & (xd < 0))[0]:          # 보유 중 거래정지 → 다시 거래되는 첫 시가에 매도
        nx = np.where(V[ev_i[j], ee[j] + days:] > 0)[0]
        if len(nx):
            xd[j] = ee[j] + days + nx[0]
            xp[j] = O[ev_i[j], xd[j]]
        else:
            state[j] = 2
    return entry, xd, xp, state


# ------------------------------------------------------------------ 테마(네이버)
THEME_URL = "https://m.stock.naver.com/api/stocks/theme"
NOT_THEME = re.compile(r"신규상장")          # 재료가 아니라 상장 시기로 묶인 그룹
HOT5, HOT15 = 0.60, 1.00                      # 거래소 투자경고 지정 기준의 상승률(5일 60%·15일 100%)
MIN_THEME_TV = 300                            # 억원. 거래가 거의 없는 테마는 순위에서 뺀다
SIDE_TOP = 12


def fetch_themes(sess) -> list[dict]:
    out = []
    for page in range(1, 8):
        js = get(sess, THEME_URL, params={"page": page, "pageSize": 100}, sleep=0.1).json()
        for g in js.get("groups") or []:
            out.append({"no": g["no"], "name": g["name"], "chg": to_num(g.get("changeRate")), "up": g.get("riseCount"),
                        "down": g.get("fallCount"), "n": g.get("totalCount")})
        if page * 100 >= (js.get("totalCount") or 0):
            break
    return out


def fetch_members(themes: list[dict], workers: int = 6) -> dict[int, list[str]]:
    def one(t):
        codes, page = [], 1
        try:
            while True:
                js = get(session(), f"{THEME_URL}/{t['no']}", params={"page": page, "pageSize": 100}, sleep=0.1).json()
                got = [x["itemCode"] for x in js.get("stocks") or [] if x.get("itemCode")]
                codes += got
                if len(got) < 100:
                    return t["no"], codes
                page += 1
        except Exception:  # noqa: BLE001
            return t["no"], codes
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return dict(ex.map(one, themes))


def leaders(codes, q: dict[str, dict], top: int = 6) -> list[str]:
    """대장주: 많이 오르면서 돈도 많이 몰린 순(등락률 × √거래대금)"""
    L = [(q[c]["chg"] * (q[c]["tv"] or 0) ** 0.5, c) for c in codes if c in q and (q[c]["chg"] or 0) > 0]
    return [c for _, c in sorted(L, reverse=True)[:top]]


def rank_themes(themes: list[dict], members: dict, q: dict[str, dict]) -> list[dict]:
    """q: {종목: {name, price, chg(%), tv(억)}}"""
    out = []
    for t in themes:
        codes = members.get(t["no"]) or members.get(str(t["no"])) or []
        tv = sum(q[c]["tv"] or 0 for c in codes if c in q)
        if NOT_THEME.search(t["name"]) or t["chg"] is None or (t["n"] or 0) < 4 or tv < MIN_THEME_TV:
            continue
        out.append({**t, "tv": round(tv), "top": leaders(codes, q)})
    return sorted(out, key=lambda t: -t["chg"])


# ------------------------------------------------------------------ 하루 한 번: 장 마감 자료로
def panel(daily: dict[str, list], upto: str | None = None, days: int = 70):
    """{종목: 일봉} → (날짜, 종목, O·H·L·C·V). upto 이후 날짜는 버린다(장중 미완성 봉 제외)."""
    cnt: dict[str, int] = {}
    for dd in daily.values():
        for r in dd[-days - 5:]:
            cnt[r[0]] = cnt.get(r[0], 0) + 1
    dates = sorted(d for d, n in cnt.items() if n >= max(1, len(daily) * 0.05) and (not upto or d <= upto))[-days:]
    ix = {d: i for i, d in enumerate(dates)}
    codes = list(daily)
    X = np.full((5, len(codes), len(dates)), np.nan)
    for i, c in enumerate(codes):
        for r in daily[c][-days - 5:]:
            j = ix.get(r[0])
            if j is not None:
                X[:, i, j] = r[1:6]
    O, H, L, C, V = X
    halt = ~(O > 0) & (C > 0)
    for a in (O, H, L):
        a[halt] = C[halt]
    V[halt] = 0
    return dates, codes, (O, H, L, C, V)


def update_log(path: Path, dates, codes, A, sig, f, names, per_setup: int = 5) -> dict:
    """화면에 띄운 후보가 실제로 어떻게 됐는지 그대로 쌓는다(고치거나 지우지 않는다)."""
    from .backtest import tax_rate
    O, H, L, C, V = A
    lg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"start": dates[-1], "trades": []}
    tr = lg["trades"]
    seen = {(t["d"], t["c"], t["s"]) for t in tr}
    for k, s in sig.items():
        idx = sorted(np.where(s[:, -1])[0], key=lambda i: -f["tv"][i, -1])[:per_setup]
        for i in idx:
            if (dates[-1], codes[i], k) not in seen:
                tr.append({"d": dates[-1], "c": codes[i], "n": names.get(codes[i], codes[i]), "s": k, "p": round(float(C[i, -1]))})
    di, ci = {d: i for i, d in enumerate(dates)}, {c: i for i, c in enumerate(codes)}
    side = COMMISSION + SLIPPAGE
    for t in tr:
        if "st" in t or t["d"] not in di or t["c"] not in ci:
            continue
        i, j = ci[t["c"]], di[t["d"]]
        en, xd, xp, st = (x[0] for x in trades(np.array([i]), np.array([j]), O, H, L, C, V))
        if st == 1:
            t["st"] = 1                                          # 살 수 없었음
        elif st == 0:
            tax = tax_rate(int(dates[xd][:4]))
            t.update(st=0, e=round(float(en)), x=round(float(xp)), xd=dates[xd],
                     r=round(float((xp * (1 - side - tax)) / (en * (1 + side)) - 1) * 100, 2))
    done = [t for t in tr if t.get("st") == 0]
    lg["sum"] = {k: {"n": len(r), "win": round(sum(x > 0 for x in r) / len(r) * 100), "avg": round(sum(r) / len(r), 2)}
                 for k in [*SETUPS, "all"] if (r := [t["r"] for t in done if k in ("all", t["s"])])}
    lg["trades"] = tr[-1500:]
    path.write_text(json.dumps(lg, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return lg


def build(sess, listing: list[dict], daily: dict[str, list], out_dir: Path, now, workers: int = 8) -> dict:
    """day.json(화면) · day_base.json(장중 갱신용 기준값) · day_log.json(실제 성적)"""
    from . import universe
    items = [it for it in listing if universe.is_excluded({**it, "trading": True}, {}) is None]
    miss = [it["code"] for it in items if it["code"] not in daily]

    def one(c):
        try:
            return c, market.fetch_daily(session(), c, 80)
        except Exception:  # noqa: BLE001
            return c, None
    with ThreadPoolExecutor(max_workers=workers) as ex:
        extra = {c: dd for c, dd in ex.map(one, miss) if dd}
    ok = {it["code"] for it in items}
    daily = {**{c: dd for c, dd in daily.items() if dd and c in ok}, **extra}
    today = now.strftime("%Y-%m-%d")
    done = now.hour * 60 + now.minute >= 15 * 60 + 35                    # 정규장이 끝난 뒤에만 오늘 봉을 쓴다
    upto = today if done else max((dd[-1][0] for dd in daily.values() if dd[-1][0] < today), default=None)
    if not done:
        prev = {r[0] for dd in list(daily.values())[:50] for r in dd if r[0] < today}
        upto = max(prev) if prev else upto
    dates, codes, A = panel(daily, upto)
    O, H, L, C, V = A
    f = features(*A)
    sig = signals(*A, f)
    names = {it["code"]: it["name"] for it in items}
    mcap = {it["code"]: it.get("mcap_eok") for it in items}
    big = set(sorted(mcap, key=lambda c: -(mcap[c] or 0))[:100])          # 시총 100위 안은 투자경고 지정 대상이 아님
    ci = {c: i for i, c in enumerate(codes)}

    closed = dates[-1] == today                          # 마지막 봉이 오늘 것인지. 장중이면 어제 봉 + 지금 가격으로 잰다
    vol = {it["code"]: it.get("volume") for it in items}

    def ret(c, n):
        """지금 가격 기준 최근 n거래일 수익률(오늘 포함)"""
        i, k = ci.get(c), n + (1 if closed else 0)
        if i is None or c not in q or C.shape[1] < k or not C[i, -k] > 0:
            return None
        return round(float(q[c]["price"] / C[i, -k] - 1) * 100, 1)

    def hot(c):
        return c not in big and ((ret(c, 5) or 0) >= HOT5 * 100 or (ret(c, 15) or 0) >= HOT15 * 100)

    def volx(c):
        """오늘 거래량 ÷ 직전 20일 평균"""
        i = ci.get(c)
        if i is None or not vol.get(c):
            return None
        va = float(f["va20"][i, -1]) if closed else float(np.mean(V[i, -20:]))
        return round(vol[c] / va, 1) if va > 0 else None
    q = {it["code"]: {"name": it["name"], "price": it["price"], "chg": it["change_pct"], "tv": (it.get("trade_value_mil") or 0) / 100}
         for it in items if it.get("price")}

    def card(c):
        x = q[c]
        return {"c": c, "n": x["name"], "p": x["price"], "chg": x["chg"], "tv": round(x["tv"]), "vr": volx(c),
                "r5": ret(c, 5), "hot": bool(hot(c)), "mc": round(mcap.get(c) or 0)}
    themes = fetch_themes(sess)
    members = fetch_members(themes)
    ranked = rank_themes(themes, members, q)
    for t in ranked:
        for n, key in ((5, "r5"), (20, "r20")):
            v = [x for x in (ret(c, n) for c in members.get(t["no"], [])) if x is not None]
            t[key] = round(sum(v) / len(v), 1) if v else None
        t["top"] = [card(c) for c in t["top"]]
    best: dict[str, dict] = {}
    for t in ranked:                                                       # 종목마다 오늘 가장 강한 테마 하나
        for c in members.get(t["no"], []):
            best.setdefault(c, t)
    cands = {}
    for k, s in sig.items():
        idx = sorted(np.where(s[:, -1])[0], key=lambda i: -f["tv"][i, -1])
        cands[k] = {"total": len(idx), "list": [
            {**card(codes[i]), "close": round(float(C[i, -1])), "day": round(float(f["chg"][i, -1]) * 100, 1),
             "tv": round(float(f["tv"][i, -1]) / 1e8), "vr": round(float(f["vr"][i, -1]), 1), "theme": (best.get(codes[i]) or {}).get("name"),
             "stop": round_tick(float(C[i, -1]) * (1 - STOP)), "tp": round_tick(float(C[i, -1]) * (1 + TARGET))}
            for i in idx[:SIDE_TOP] if codes[i] in q]}
    res = {"at": now.strftime("%Y-%m-%d %H:%M KST"), "date": dates[-1], "themes": ranked, "cands": cands,
           "rules": {"stop": STOP * 100, "target": TARGET * 100, "days": DAYS}, "setups": SETUPS}
    (out_dir / "day.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    with np.errstate(all="ignore"):
        va20, hi20 = np.nanmean(V[:, -20:], axis=1), np.nanmax(H[:, -20:], axis=1)
    base = {"date": dates[-1], "s": {c: [round(float(hi20[i]), 1), round(float(va20[i]))] for c, i in ci.items()
                                     if np.isfinite(hi20[i]) and np.isfinite(va20[i]) and va20[i] > 0},
            "m": {str(k): v for k, v in members.items()}}
    (out_dir / "day_base.json").write_text(json.dumps(base, separators=(",", ":")), encoding="utf-8")
    if done or upto != today:
        update_log(out_dir / "day_log.json", dates, codes, A, sig, f, names)
    log.info("단타: %s 기준 테마 %d개, 후보 %s", dates[-1], len(ranked), {k: v["total"] for k, v in cands.items()})
    return res


# ------------------------------------------------------------------ 장중 10분마다: 시세 목록만으로
def intraday(sess, listing: list[dict], base: dict) -> dict:
    """전 종목 시세 + 어제까지의 기준값(20일 최고가·평균 거래량)으로 지금 강한 테마와 '오늘 조건을 채운' 종목을 낸다."""
    from . import universe
    q, vol = {}, {}
    for it in listing:
        if it.get("price") and universe.is_excluded({**it, "trading": True}, {}) is None:
            q[it["code"]] = {"name": it["name"], "price": it["price"], "chg": it["change_pct"], "tv": (it.get("trade_value_mil") or 0) / 100}
            vol[it["code"]] = it.get("volume")
    ref = base.get("s") or {}

    def row(c):
        x, b = q[c], ref.get(c)
        return [c, x["name"], x["price"], x["chg"], round(x["tv"]), round(vol[c] / b[1], 1) if b and vol.get(c) else None]
    themes = rank_themes(fetch_themes(sess), base.get("m") or {}, q)[:40]
    for t in themes:
        t["top"] = [row(c) for c in t["top"]]
    brk, lim = [], []
    for c, x in q.items():
        b = ref.get(c)
        if not b or not vol.get(c) or x["price"] < 1000 or x["tv"] < 100 or x["chg"] is None:
            continue
        if x["chg"] >= 29:
            lim.append(row(c))
        elif 5 <= x["chg"] <= 20 and x["price"] > b[0] and vol[c] >= 3 * b[1]:
            brk.append(row(c))
    key = lambda r: -r[4]  # noqa: E731
    return {"themes": themes, "breakout": sorted(brk, key=key)[:SIDE_TOP], "limitup": sorted(lim, key=key)[:SIDE_TOP]}
