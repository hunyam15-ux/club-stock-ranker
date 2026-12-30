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

import numpy as np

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
