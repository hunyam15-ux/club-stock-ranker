"""종목별 매매 전략(분할매수·손절·익절)과 포트폴리오 비중·현금 비중."""
from __future__ import annotations

import math

from .aipicks import SEAT, picked
from .scoring import GRADES
from .util import clamp, round_sum, round_tick


def entry_plan(price: float, deriv: dict, cfg: dict) -> dict:
    sc = cfg["strategy"]
    supports = sorted({round(deriv[f"low_{n}d"]) for n in sc["support_lookbacks"]
                       if deriv.get(f"low_{n}d") and deriv[f"low_{n}d"] < price}, reverse=True)
    steps = []
    used = set()
    for i, (pct, frac) in enumerate(zip(sc["entry_steps_pct"], sc["entry_split"])):
        target = price * (1 + pct / 100)
        basis = "현재가" if pct == 0 else f"현재가 {pct:+.0f}%"
        if i > 0:
            for sp in supports:
                if sp in used:
                    continue
                if abs(sp / target - 1) * 100 <= sc["support_snap_pct"]:
                    target = sp * 1.005  # 지지선 바로 위
                    lb = next(n for n in sc["support_lookbacks"] if round(deriv[f"low_{n}d"]) == sp)
                    basis = f"{lb}일 저점(지지선) 부근"
                    used.add(sp)
                    break
        steps.append({"step": i + 1, "price": round_tick(target, "down" if i else "nearest"),
                      "fraction": frac, "basis": basis})
    tot = sum(s["fraction"] for s in steps)
    avg = sum(s["price"] * s["fraction"] for s in steps) / tot

    # 손절: 평균진입가 -8% 와 (3차 매수가 아래) 주요 지지선 -2% 중 높은 가격 = 먼저 닿는 쪽
    stop_pct_price = avg * (1 + sc["stop_loss_pct"] / 100)
    last_entry = steps[-1]["price"]
    below = [sp for sp in supports if sp < last_entry]
    stop_sup_price = below[0] * (1 + sc["stop_below_support_pct"] / 100) if below else None
    if stop_sup_price and stop_sup_price > stop_pct_price and stop_sup_price < last_entry:
        stop, stop_basis = stop_sup_price, f"지지선({below[0]:,.0f}원) {sc['stop_below_support_pct']}% 이탈"
    else:
        stop, stop_basis = stop_pct_price, f"평균 진입가 {sc['stop_loss_pct']}%"
    stop = min(stop, last_entry * 0.98)
    return {"entries": steps, "avg_entry": round_tick(avg), "stop": round_tick(stop, "down"),
            "stop_basis": stop_basis, "supports": supports}


def exit_plan(price: float, target: float | None, cfg: dict) -> dict:
    sc = cfg["strategy"]
    if not target or target <= price:
        return {"tp1": None, "tp2": None, "trailing_pct": sc["trailing_stop_pct"],
                "note": "목표가가 없거나 현재가 이하 → 신규 매수 대상 아님, 보유 시 추적 손절만 적용"}
    tp1 = price + (target - price) * sc["take_profit_1_progress"]
    return {"tp1": round_tick(tp1), "tp1_fraction": sc["take_profit_1_fraction"], "tp2": round_tick(target),
            "trailing_pct": sc["trailing_stop_pct"], "note": None}


def quality_gate(s: dict, qc: dict) -> str | None:
    """포트폴리오에 담기 전 재무 품질 관문. 통과면 None, 아니면 이유.
    (대가 점검표·F-스코어 = DART 사업보고서 여러 해, day-trader-skill-kr 기준)"""
    if not qc.get("enabled", True):
        return None
    fs, ms = s.get("fscore"), s.get("masters")
    fin = s.get("is_financial")
    if not ms or not fs:
        return "재무 이력(DART 사업보고서) 수집 전 — 확인 안 된 종목은 담지 않음"
    rows = s.get("_fin_rows") or []
    last = rows[-1] if rows else {}
    if (last.get("ni_parent") or 0) <= 0:
        return f"{last.get('year', '')} 사업연도 순손실"
    if not fin:
        need = qc["min_fscore"] if fs["known"] >= 8 else max(3, round(qc["min_fscore"] * fs["known"] / 8))
        if fs["score"] < need:
            return f"F-스코어 {fs['score']}/{fs['known']} (기준 {need}↑) — 재무 개선 신호 부족"
        f3 = [r.get("ocf", 0) - r.get("capex", 0) for r in rows[-3:] if r.get("ocf") is not None and r.get("capex") is not None]
        if len(f3) >= 2 and sum(1 for x in f3 if x > 0) < 2:
            return "최근 3년 중 잉여현금흐름 플러스가 2년 미만"
        dr = (last.get("liabilities") or 0) / last["equity"] if last.get("equity") else None
        if dr is not None and dr > qc["max_debt_ratio"] / 100:
            return f"부채비율 {dr * 100:.0f}% > {qc['max_debt_ratio']}%"
    if ms.get("known", 0) >= qc["masters_min_known"] and (ms.get("ratio") or 0) < qc["min_masters_ratio"]:
        return (f"대가 기준 {ms['met']}/{ms['known']}개 충족({ms['ratio'] * 100:.0f}%) — "
                f"기준 {qc['min_masters_ratio'] * 100:.0f}%↑")
    return None


def _pct(vals: dict, higher=True, ref: dict | None = None) -> dict:
    """백분위(0~100). 값이 없는 종목은 결과에서 빠진다. ref 를 주면 그 후보군 안에서 몇 번째에 해당하는지로 잰다."""
    import bisect
    good = lambda d: {k: v for k, v in d.items() if v is not None and v == v}  # noqa: E731
    if ref is None:
        xs = sorted((v, k) for k, v in good(vals).items())
        n = len(xs)
        return {k: ((i + 0.5) / n * 100 if higher else 100 - (i + 0.5) / n * 100) for i, (_, k) in enumerate(xs)}
    xs = sorted(good(ref).values())
    if not xs:
        return {}
    q = {k: (bisect.bisect_left(xs, v) + bisect.bisect_right(xs, v)) / 2 / len(xs) * 100 for k, v in good(vals).items()}
    return {k: v if higher else 100 - v for k, v in q.items()}


PICK_PARTS = [("quality", "퀄리티"), ("value", "가치"), ("growth", "성장"), ("flow", "주가 흐름")]
BLANK = 30.0          # 자료가 없는 항목의 점수(보수적)


def pick_scores(stocks: list[dict], sel: dict) -> None:
    """종목 점수. 화면·순위·포트폴리오·AI 조사 순서가 모두 이 하나를 쓴다. 각 종목에 s["pick"] 을 단다.
    큰 회사끼리 줄을 세운 순위가 점수다. 작은 회사(small=True)는 그 줄에 끼워 넣었을 때의 자리로 잰다.
    퀄리티 = 대가 기준 충족률·F-스코어·ROE / 가치 = 이익·자산·FCF 수익률(+목표가 여력) / 성장 = 이익 전망과 최근 실적·수주 /
    주가 흐름 = 추세(최근 1개월을 뺀 12개월 수익률과 최근 3개월 수익률의 평균)와 안정성(낮은 변동성)을 sel["flow"] 의 비율로 합친 것.
    자료가 없는 항목은 30점. 조건을 벗어난 만큼 깎으면(checks) 기본점수(base)다.
    마지막으로 AI 점수(aipicks.attach 가 단 ai_score)를 sel["ai"]["weight"] 만큼 섞는다. 조사하지 않은 종목의 AI 점수는 가운데 값(blank)으로 둔다 → 조사를 안 했다는 이유로 순위가 오르지 않는다."""
    def inv(x):
        return 1 / x if x and x > 0 else None

    def lost(s):      # 적자 회사는 PER 이 없다. 비워 두면 적자가 점수에 안 보이므로 마지막 사업연도 손실 ÷ 시총(마이너스)으로 잰다
        ni = (s.get("_fin_rows") or [{}])[-1].get("ni_parent") or 0
        return ni / (s["mcap_eok"] * 1e8) if ni < 0 and s.get("mcap_eok") else None

    def mean(xs):
        return sum(BLANK if x is None else x for x in xs) / len(xs)

    def raw(L):
        R = {k: {} for k in ("ep", "bp", "fy", "roe", "up", "gr", "mom", "m3", "vol")}
        for s in L:
            c, comps = s["code"], s["score"].get("components") or {}
            ep = s["ep"] if "ep" in s else inv(s.get("per")) or lost(s)
            bp = s["bp"] if "bp" in s else inv(s.get("pbr"))
            f = s["fcfy"] if "fcfy" in s else (s.get("masters") or {}).get("fcf_yield")
            # 이익 전망과 최근 실적 가운데 한쪽이 없으면 그쪽은 30점: 전망이 없는 작은 회사가 한 분기 잘 나왔다고 맨 위로 오지 않게
            g = [(comps.get(k) or {}).get("score") for k in ("growth", "alpha")]
            R["ep"][c], R["bp"][c], R["fy"][c] = ep, bp, None if s.get("is_financial") else f
            R["roe"][c] = ep / bp if ep is not None and bp else None
            R["up"][c], R["gr"][c] = s["score"].get("upside_pct"), mean(g) if any(x is not None for x in g) else s.get("growth")
            R["mom"][c], R["m3"][c], R["vol"][c] = s.get("mom"), s.get("ret_3m"), s.get("vol_annual")
        return R
    big = [s for s in stocks if not s.get("small")] or stocks
    rest = [s for s in stocks if s.get("small")] if big is not stocks else []
    base, W, F, mix = raw(big), sel["weights"], sel.get("flow") or {"trend": 1, "low_vol": 1}, sel.get("ai")
    goal = sum(v is not None for v in base["up"].values()) * 2 >= len(big)      # 과거 자료에는 목표가 기록이 없다
    for L in (big, rest):
        P = {k: _pct(v, higher=k != "vol", ref=None if L is big else base[k]) for k, v in (base if L is big else raw(L)).items()}
        for s in L:
            c, m, f = s["code"], s.get("masters") or {}, s.get("fscore") or {}
            past = [x for x in (m["ratio"] * 100 if m.get("ratio") is not None else None, f["score"] / f["known"] * 100 if f.get("known") else None) if x is not None]
            part = {
                "quality": mean([*(past or [None]), P["roe"].get(c), *(x for x in s.get("quality_extra") or [] if x is not None)]),
                "value": mean([P["ep"].get(c), P["bp"].get(c), *([] if s.get("is_financial") else [P["fy"].get(c)]), *([P["up"].get(c)] if goal else [])]),
                "growth": P["gr"].get(c, BLANK), "trend": mean([P["mom"].get(c), P["m3"].get(c)]), "low_vol": P["vol"].get(c, BLANK),
            }
            part["flow"] = sum(F[k] * part[k] for k in F) / sum(F.values())
            s["pick"] = {k: round(v) for k, v in part.items()}
            minus = [{k: x[k] for k in ("k", "pts", "note")} for x in checks(s, sel) if x["pts"]]
            own = tot = max(0.0, sum(w * part[k] for k, w in W.items()) / sum(W.values()) - sum(x["pts"] for x in minus))
            ai = s.get("ai_score") if mix else None
            if mix:
                tot = own * (1 - mix["weight"]) + (ai["score"] if ai else mix["blank"]) * mix["weight"]
            s["pick"] = {"score": round(tot, 1), "base": round(own, 1), **s["pick"], **({"minus": minus} if minus else {}), **({"ai": ai} if ai else {})}


def checks(s: dict, sel: dict) -> list[dict]:
    """점수를 깎는 조건마다 이 종목이 얼마나 벗어났나. pts 가 깎는 점수이고 0 이면 통과. 숫자는 config 의 strategy.selection.minus.
    조건에 안 맞는다고 빼지 않고 벗어난 만큼만 깎는다(2027-01-01 사용자 결정: 시총·200일 평균·목표가 때문에 AI가 고른 종목이 점수표에서 빠지지 않게)."""
    M, out = sel.get("minus") or {}, []

    def cap(v):       # 억 단위 → '1조 원' · '3,000억 원' · '500억 달러'
        return (f"{v / 10000:,.1f}".removesuffix(".0") + "조" if v >= 10000 else f"{v:,.0f}억") + (" 달러" if s.get("mcap_usd") else " 원")

    def num(v):
        return f"{v:.0f}" if v >= 9.95 else f"{v:.1f}"

    def add(k, name, pts, note):
        out.append({"k": k, "name": name, "pts": round(pts, 1), "note": note})

    def far(k, short):      # 기준에서 모자란 크기 → 깎는 점수
        return min(M[k]["max"], max(0.0, short) * M[k]["per"])
    if M.get("size"):
        v, big = s["mcap_usd"] / 1e8 if s.get("mcap_usd") else s.get("mcap_eok") or 0, M["size"]["big"]
        add("size", "회사 크기", far("size", math.log2(big / max(v, 1))), f"시총 {cap(v)}" + (f"({cap(big)} 미만)" if v < big else ""))
    if M.get("value"):
        v, need = s["pick"]["value"], M["value"]["need"]
        add("value", "이익·자산에 비한 가격", far("value", need - v), f"비싼 편(가치 {v}점)" if v < need else f"가치 {v}점")
    if M.get("target") and "upside_pct" in s["score"]:
        up, what = s["score"]["upside_pct"], "적정가" if str(s.get("target_source") or "").startswith("내재가치") else "목표가"
        over = 1 / max(1 + (up or 0) / 100, 0.01)
        add("target", f"{what}까지 남은 폭", 0 if up is None else far("target", M["target"]["need"] - up),
            "목표가를 계산할 자료가 없음" if up is None else f"{what}까지 {num(up)}% 남음" if up > 0 else f"{what}의 {over:.0f}배" if over >= 2 else f"{what}보다 {num((over - 1) * 100)}% 비쌈")
    if M.get("trend"):
        g = s.get("gap200")
        add("trend", "200일 평균", far("trend", -(g or 0)), "상장한 지 200일이 안 됨" if g is None else f"200일 평균보다 {num(abs(g))}% {'높음' if g >= 0 else '낮음'}")
    return out


def blocked(s: dict, sel: dict) -> tuple[str, str] | None:
    """담지 않는 이유 (등급, 설명). 화면의 등급과 포트폴리오 선정이 이 함수 하나를 같이 쓴다 → '비쌈'이나 '관망'으로 표시한 종목이 담기는 일이 없다.
    이미 담은 종목도, AI 가 추천한 종목도 똑같이 본다.
    cut 은 조건에 안 맞으면 아예 빼던 예전 방식이고, 지금은 과거 성적을 견주어 볼 때만 쓴다(config 의 backtest.variants)."""
    p, need, cut = s["pick"], sel.get("min_score", 0), sel.get("cut") or {}
    if s.get("extra") or (cut.get("small") and s.get("small")):
        return "white", "시총이 기준보다 작아 점수로는 담지 않음"
    if p["value"] < (cut.get("value") or 0):
        return "red", f"비싼 편(가치 {p['value']}점)"
    if cut.get("trend") and s.get("trend_break") and not (cut.get("exempt") and p["value"] >= cut["exempt"]["value"] and p["quality"] >= cut["exempt"]["quality"]):
        return "white", "주가가 200일 평균 아래"
    if p["score"] < need:
        dear = sum(x["pts"] for x in p.get("minus") or [] if x["k"] in ("value", "target"))      # 비싸서 깎인 점수만 아니면 담았을 종목
        return "red" if p["score"] + dear >= need else "white", f"{need}점이 안 됨"
    return None


def unify(stocks: list[dict], sel: dict) -> None:
    """점수를 매기고 등급을 단다(2027-01-01: 점수가 둘이라 '비싸다'고 표시한 종목이 큰 비중으로 담기던 모순을 없앰).
    s["score"]: total(점수) · grade · why(등급 이유와 깎은 점수) · reason(한 줄 근거). 1차 점수는 screen 에 남긴다."""
    pick_scores(stocks, sel)
    names = dict(PICK_PARTS)
    for s in stocks:
        sc, p = s["score"], s["pick"]
        grade, no = blocked(s, sel) or ("green" if p["score"] >= sel.get("green_score", 65) else "yellow", "")
        why = " · ".join([no] * bool(no) + [f"{x['note']} −{x['pts']:g}점" for x in p.get("minus") or []])
        best = sorted((k for k in names if p[k] >= 70), key=lambda k: -p[k])[:2]
        bad = [k for k in names if p[k] <= 30][:1]
        txt = " · ".join([f"{names[k]} {p[k]}점" for k in best] + [f"{names[k]} {p[k]}점(약함)" for k in bad])
        sc.update(screen=sc.get("total"), total=p["score"], grade=grade, grade_emoji=GRADES[grade]["emoji"], grade_label=GRADES[grade]["label"], why=why, flags=[],
                  reason=" / ".join(x for x in (why, txt) if x) or "두드러진 항목 없음")


def value_picks(elig: list[dict], taken: list[dict], groups: dict, sel: dict, prev_value: set) -> list[dict]:
    """가치주 자리: 200일 평균을 보지 않고 싼 순서로. 한 번 담으면 싸지 않게 될 때(가치 점수 exit_value 미만)까지 보유."""
    vs = sel["value_slots"]
    codes, used, out = {s["code"] for s in taken}, set(groups), []

    def ok(s):
        p = s["pick"]
        held = s["code"] in prev_value
        loss = s.get("loss") or ((s.get("_fin_rows") or [{}])[-1].get("ni_parent") or 0) < 0
        if vs.get("skip_holdco") and s.get("is_holdco"):      # 지주사는 늘 싸게 거래돼(지주 할인) '싸다'가 신호가 되지 못한다
            return False
        return (s["code"] not in codes and not loss and p["quality"] >= vs["min_quality"]
                and p["value"] >= (vs["exit_value"] if held else vs["min_value"]) and (held or not vs.get("turn") or s.get("turned")))
    for s in sorted((s for s in elig if ok(s)), key=lambda s: (s["code"] not in prev_value, -s["pick"]["value"], -s["pick"]["score"])):
        g = s.get("group") or s.get("name") or s["code"]
        if g in used:
            continue
        used.add(g)
        out.append(s)
        if len(out) >= vs["n"]:
            break
    return out


def portfolio_weights(stocks: list[dict], cash_pct: float, cfg: dict, prev: set | None = None, prev_value: set | None = None, ai: dict | None = None) -> dict:
    """코어(대형주) & 새틀라이트(중소형) + 분산 규칙 + 가치 가중.
    - selection.mode=pool: 선정 점수(pick_scores)순으로 훑으며 담는다.
      코어: 시총 기준 이상 · 퀄리티 통과, 최대 core_size / 새틀라이트: 중소형, 최대 satellite_size
    - 분산: 같은 그룹은 1종목(지주사-자회사 중복 방지), 한 섹터 최대 max_per_sector 종목,
      섹터 합계는 주식 몫의 max_sector_pct 까지(넘치면 지수 ETF로)
    - 새틀라이트가 🟢 · 총점 boost_score 이상이면 boost_ratio·boost_max_weight 까지 허용
    - 비중 ∝ 등급배수 × 총점 × (1+안전마진) ÷ 변동성, 상한으로 남는 몫은 지수 ETF
    - ai(aipicks.load 의 결과)의 out 에 있는 종목은 점수가 높아도 share 만큼만 담는다(0 이면 담지 않는다). AI 의 의견은 이미 점수에 섞여 있다
    - 왜 담았고 왜 뺐는지(log)를 함께 돌려준다"""
    sc = cfg["strategy"]
    cs = sc["core_satellite"]
    dv = sc.get("diversification", {})
    mult = sc["grade_multiplier"]
    max_sec = dv.get("max_per_sector", 99)
    qc = sc.get("quality_gate", {"enabled": False})
    hb = sc.get("hold_bonus", 0)
    prev = prev or set()
    sel = sc.get("selection") or {}
    pool_mode = sel.get("mode") == "pool"
    if pool_mode:
        elig = [s for s in stocks if s["score"]["total"] is not None]
        pick_scores(elig, sel)
    else:           # 이전 방식: 전 종목 저평가 점수 순위의 🟢·🟡
        elig = [s for s in stocks if s["score"]["grade"] in ("green", "yellow") and s["score"]["total"]]

    vs = sel.get("value_slots") if pool_mode else None
    investable = 100 - cash_pct
    ai_out = (ai or {}).get("out", {})
    fo = sel.get("focus")
    main_size, room = score_seats(investable, cs["core_size"], vs)

    def T(s):
        if pool_mode:
            return s["pick"]["score"]
        return s["score"]["total"]

    def entry(s, **kw):     # 담은 이유·뺀 이유 한 줄
        nm = s.get("name") or s["code"]
        return {"code": s["code"], "name": nm, "sector": s.get("sector") or "미분류", "group": s.get("group") or nm, "total": T(s), "pick": s.get("pick"),
                "held": s["code"] in prev, "masters": (s.get("masters") or {}).get("met"), "masters_known": (s.get("masters") or {}).get("known"),
                "fscore": (s.get("fscore") or {}).get("score"), "grade": s["score"]["grade"], "mcap_eok": s.get("mcap_eok"),
                "holdco": bool(s.get("is_holdco")), **kw}

    # 이미 들고 있는 종목은 hold_bonus 만큼 유리하게(매일 종목이 바뀌는 회전율을 줄인다 — 백테스트로 검증)
    eff = {s["code"]: T(s) + (hb if s["code"] in prev else 0) for s in elig}
    elig.sort(key=lambda s: -eff[s["code"]])
    core, sat, log = [], [], []
    groups: dict[str, str] = {}
    sec_n: dict[str, int] = {}
    skipped = 0
    for s in elig:
        if len(core) >= main_size and len(sat) >= cs["satellite_size"] and (skipped >= 6 or len(log) >= 16):
            break
        big = (s.get("mcap_eok") or 0) >= cs["core_min_mcap_eok"]
        bucket = "코어" if big else "새틀라이트"
        nm = s.get("name") or s["code"]
        g, sec = s.get("group") or nm, s.get("sector") or "미분류"
        why = None
        gate = s.get("pre_gate") or quality_gate(s, qc)
        if s["code"] in ai_out and not ai_out[s["code"]]["share"]:
            why = ai_out[s["code"]]["why"]
        elif big and s["score"].get("quality_fails") and sel.get("require_quality", True):
            why = "퀄리티 미달(" + ", ".join(s["score"]["quality_fails"]) + ") — 코어는 퀄리티 통과 대형주만"
        elif gate:
            why = gate
        elif pool_mode and blocked(s, sel):
            why = blocked(s, sel)[1]
        elif dv.get("one_per_group", True) and g in groups:
            why = f"같은 {g} 그룹({groups[g]})이 이미 들어감 — 그룹 중복 방지"
        elif sec_n.get(sec, 0) >= max_sec:
            why = f"{sec} 섹터는 이미 {max_sec}종목 — 섹터 쏠림 방지"
        elif bucket == "코어" and len(core) >= main_size:
            why = f"점수가 더 높은 {'' if fo else '코어 '}{main_size}종목으로 이미 참"
        elif bucket == "새틀라이트" and len(sat) >= cs["satellite_size"]:
            why = f"점수가 더 높은 새틀라이트 {cs['satellite_size']}종목으로 이미 참"
        if why:
            skipped += 1
            log.append(entry(s, bucket=bucket, status="out", why=why, **({"ai": True} if s["code"] in ai_out else {})))
        else:
            (core if bucket == "코어" else sat).append(s)
            groups[g] = nm
            sec_n[sec] = sec_n.get(sec, 0) + 1
            log.append(entry(s, bucket=bucket, status="in", why=f"{'' if sel.get('focus') else bucket + ' '}후보 중 {len(core) if bucket == '코어' else len(sat)}위"
                             + (f" (보유 유지 가산 +{hb})" if s["code"] in prev and hb else "")))

    boost = any((pool_mode or s["score"]["grade"] == "green") and T(s) >= cs["boost_score"] for s in sat)
    sat_ratio = cs["boost_ratio"] if boost else 1 - cs["core_ratio"]
    budgets = {"코어": investable * (1 - sat_ratio), "새틀라이트": investable * sat_ratio}
    if not sat:
        budgets = {"코어": investable, "새틀라이트": 0}
    for s in stocks:
        s["weight_pct"], s["bucket"], s["weight_why"] = 0.0, None, None
        s["ai_share"] = ai_out.get(s["code"], {}).get("share", 1)

    def conviction(s):
        mos = s.get("mos_pct")
        vw = (1 + clamp(mos or 0, -50, 100) / 100) if sc.get("value_weighting") else 1
        return (1.0 if pool_mode else mult.get(s["score"]["grade"], 0)) * T(s) * vw

    # 위험 균형: 각 종목이 포트폴리오 변동성에 기여하는 몫 ∝ 확신도(점수×안전마진).
    # 공분산은 최근 1년 일간 수익률(대각 쪽으로 30% 수축) → 서로 같이 움직이는 종목은 함께 줄어든다.
    picks0 = core + sat
    cov, codes = risk_model(picks0, sc.get("risk_model", {}))
    erc_w = erc_weights(cov, [conviction(x) for x in picks0]) if cov is not None else None
    raw_of = {}
    for i, x in enumerate(picks0):
        if sc.get("equal_weight"):
            raw_of[x["code"]] = 1.0
        elif erc_w is not None:
            raw_of[x["code"]] = erc_w[i]
        else:  # 시계열이 모자라면 예전 방식(확신도 ÷ 변동성)
            raw_of[x["code"]] = conviction(x) / clamp(x.get("vol_annual") or 40.0, 15, 120)

    caps = {"코어": sc["max_weight_pct"], "새틀라이트": cs["boost_max_weight_pct"] if boost else cs["satellite_max_weight_pct"]}
    for name, bucket in (("코어", core), ("새틀라이트", sat)):
        w = _alloc({x["code"]: raw_of[x["code"]] for x in bucket}, budgets[name], caps[name])
        for x in bucket:
            x["weight_pct"], x["bucket"] = w.get(x["code"], 0.0), name

    if fo and picks0:   # 점수 집중형: 상한 없이 점수 차이만큼 비중 차이
        full = min(1.0, len(picks0) / main_size)      # 점수가 모자라 비는 자리는 지수 ETF
        fw = focus_weights({x["code"]: T(x) for x in picks0}, room * full, fo, {x["code"]: x["ai_share"] for x in picks0})
        for x in picks0:
            x["weight_pct"] = fw.get(x["code"], 0.0)
        for x in [x for x in picks0 if x["code"] not in fw]:   # 너무 작은 몫은 버린다
            x["bucket"] = None
            core[:], sat[:] = [y for y in core if y is not x], [y for y in sat if y is not x]
            next(e for e in log if e["code"] == x["code"]).update(status="out", why=f"점수 차이로 비중이 {fo['min_pct']}% 미만")

    vals = value_picks(elig, core, {s.get("group") or s.get("name") or s["code"]: 1 for s in core}, sel, prev_value or set()) if vs else []
    for s in vals:      # 가치주 자리: 한 자리에 주식 몫의 1/정원씩 같은 비중
        s["weight_pct"], s["bucket"] = investable / cs["core_size"], "가치주"
        e = next((e for e in log if e["code"] == s["code"]), None)
        if e is None:
            e = entry(s)
            log.append(e)
        e.update(status="in", bucket="가치주", why=f"가치주 자리 — 가치 점수 {s['pick']['value']} (200일 평균은 보지 않음)")
    core += vals
    for s in core + sat:
        if pool_mode and picked(s):       # 담는 방법은 같고, 화면에 AI 추천이라고 적으려는 것
            s["bucket"] = SEAT

    # 섹터 합계 상한(주식 몫 대비)
    sec_cap = investable * dv.get("max_sector_pct", 100) / 100
    trimmed = []
    picks = core + sat
    for sec in {s.get("sector") or "미분류" for s in picks}:
        mem = [s for s in picks if (s.get("sector") or "미분류") == sec]
        tot = sum(s["weight_pct"] for s in mem)
        if tot > sec_cap + 1e-9:
            f = sec_cap / tot
            for s in mem:
                s["weight_pct"] *= f
            trimmed.append(sec)
    risk = portfolio_risk(picks, cov, codes)
    for s in picks:
        vol = s.get("vol_annual")
        mos = s.get("mos_pct")
        parts = [SEAT] if s["bucket"] == SEAT else []
        parts.append(f"가치 점수 {s['pick']['value']}" if s["bucket"] == "가치주" else f"점수 {T(s):.0f}")
        rc = (risk.get("contrib") or {}).get(s["code"])
        if mos is not None:
            parts.append(f"안전마진 {mos:+.0f}%")
        if vol is not None:
            parts.append(f"변동성 {vol:.0f}%")
        cap = caps.get(s["bucket"], 100)
        hit = " · 상한 도달" if s["weight_pct"] >= cap - 0.05 else ""
        cut = " · 섹터 상한으로 축소" if (s.get("sector") or "미분류") in trimmed else ""
        if rc is not None:
            parts.append(f"위험 기여 {rc:.0f}%")
        s["weight_why"] = " · ".join(parts) + f" → {s['weight_pct']:.1f}% " + ("" if fo else f" (한 종목 상한 {cap:.0f}%{hit}{cut})")
        s["weight_pct"] = round(s["weight_pct"], 1)
    used = sum(s["weight_pct"] for s in stocks)

    for e in log:
        if e["status"] == "in":
            s = next(x for x in picks if x["code"] == e["code"])
            e["weight_pct"] = s["weight_pct"]
    sectors: dict[str, dict] = {}
    for s in sorted(picks, key=lambda x: -x["weight_pct"]):
        d = sectors.setdefault(s.get("sector") or "미분류", {"sector": s.get("sector") or "미분류", "pct": 0.0, "stocks": []})
        d["pct"] += s["weight_pct"]
        d["stocks"].append({"code": s["code"], "name": s.get("name") or s["code"], "pct": s["weight_pct"], "bucket": s["bucket"]})
    etf = round(max(0.0, investable - used), 1)
    sec_list = sorted(sectors.values(), key=lambda d: -d["pct"])
    for d in sec_list:
        d["pct"] = round(d["pct"], 1)
    if etf > 0:
        sec_list.append({"sector": "지수 ETF(코스피200)", "pct": etf, "stocks": [], "etf": True})
    return {"core": [s["code"] for s in core], "satellite": [s["code"] for s in sat], "value": [s["code"] for s in vals], "budgets": budgets,
            "satellite_boost": boost, "index_etf_pct": etf, "caps": caps, "log": log, "sectors": sec_list,
            "risk": risk, "hold_bonus": hb, "prev": sorted(prev),
            "rules": {"version": sel.get("version"), "one_per_group": dv.get("one_per_group", True), "max_per_sector": max_sec,
                      "max_sector_pct": dv.get("max_sector_pct"), "core_size": cs["core_size"],
                      "satellite_size": cs["satellite_size"], "core_min_mcap_eok": cs["core_min_mcap_eok"],
                      "mode": sel.get("mode", "grade"), "min_score": sel.get("min_score"), "minus": sel.get("minus"), "focus": fo, "value_slots": vs,
                      "weights": sel.get("weights"), "pool_n": len(elig)}}


def score_seats(investable: float, size: int, vs: dict | None) -> tuple[int, float]:
    """점수로 채울 자리 수와 그 비중의 합: 정원에서 가치주 자리를 뺀 나머지"""
    n = size - (vs["n"] if vs else 0)
    return n, investable * n / size


def focus_weights(scores: dict[str, float], budget: float, fo: dict, share: dict[str, float] | None = None) -> dict[str, float]:
    """점수 1등을 기준으로 temperature 점 벌어질 때마다 비중이 약 2.7배 차이(상한 없음).
    한 종목이 크게 앞서면 사실상 몰빵, 비슷하면 나눠 담는다. share: 종목마다 점수로 정한 몫에서 담는 비율(AI 가 기다리기로 한 종목은 0.5). 덜 담은 몫은 나머지 종목에 나뉜다."""
    import math
    live = dict(scores)
    while live:
        top = max(live.values())
        raw = {c: math.exp((v - top) / fo["temperature"]) * (share or {}).get(c, 1) for c, v in live.items()}
        tot = sum(raw.values())
        w = {c: budget * v / tot for c, v in raw.items()}
        small = [c for c, v in w.items() if v < fo.get("min_pct", 0)]
        if not small or len(live) == 1:
            return w
        live.pop(min(small, key=lambda c: live[c]))
    return {}


def merge_focus(port: dict, kr: list[dict], up: dict, us_: list[dict], investable: float, cfg: dict, prev: set) -> None:
    """국내·해외 후보를 한 줄로 세워 상위 종목만, 점수대로 비중을 다시 매긴다. port·up 과 각 종목을 고친다.
    가치주 자리(value_slots)는 시장마다 하나씩(모자라면 다른 시장에서) 같은 비중으로 채운다."""
    sel, hb = cfg["strategy"]["selection"], cfg["strategy"].get("hold_bonus", 0)
    fo, size, vs = sel["focus"], cfg["strategy"]["core_satellite"]["core_size"], sel.get("value_slots")
    held = [(m, s) for m, L in (("KR", kr), ("US", us_)) for s in L if s.get("weight_pct")]
    main, room = score_seats(investable, size, vs)
    cand = sorted((x for x in held if x[1].get("bucket") != "가치주"), key=lambda x: -(x[1]["pick"]["score"] + (hb if x[1]["code"] in prev else 0)))
    full = min(1.0, len(cand) / main)
    fw = focus_weights({s["code"]: s["pick"]["score"] for _, s in cand[:main]}, room * full, fo, {s["code"]: s.get("ai_share", 1) for _, s in cand[:main]})
    vals = []
    if vs:
        q = {m: list(p.get("value") or []) for m, p in (("KR", port), ("US", up))}
        while len(vals) < vs["n"] and any(q.values()):
            for m in ("KR", "US"):
                if q[m] and len(vals) < vs["n"]:
                    vals.append(q[m].pop(0))
    fw.update({c: investable / size for c in vals})
    fw = round_sum(fw)
    top = {s["code"] for _, s in cand[:main]}
    for (m, s) in held:
        w = fw.get(s["code"], 0.0)
        p = port if m == "KR" else up
        e = next(e for e in p["log"] if e["code"] == s["code"])
        s["weight_pct"] = w
        if w:
            e["weight_pct"] = w
            s["weight_why"] = re_arrow(s.get("weight_why"), w)
            continue
        val = s.get("bucket") == "가치주"
        s["bucket"], s["weight_why"] = None, None
        e.pop("weight_pct", None)
        e.update(status="out", why="가치주 자리가 더 싼 종목으로 참" if val
                 else f"국내·해외를 합친 상위 {main}종목에 들지 못함" if s["code"] not in top else f"점수 차이로 비중이 {fo['min_pct']}% 미만")
        p["core"] = [c for c in p["core"] if c != s["code"]]
    for p, L in ((port, kr), (up, us_)):
        p["value"] = [c for c in p.get("value") or [] if c in vals]
        by: dict[str, dict] = {}
        for s in sorted((s for s in L if s.get("weight_pct")), key=lambda x: -x["weight_pct"]):
            d = by.setdefault(s.get("sector") or "미분류", {"sector": s.get("sector") or "미분류", "pct": 0.0, "stocks": []})
            d["pct"] = round(d["pct"] + s["weight_pct"], 1)
            d["stocks"].append({"code": s["code"], "name": s.get("name") or s["code"], "pct": s["weight_pct"], "bucket": s["bucket"]})
        p["sectors"], p["index_etf_pct"] = sorted(by.values(), key=lambda d: -d["pct"]), 0.0
    left = investable - sum(fw.values())
    port["index_etf_pct"] = round(left, 1) if left > 0.5 else 0.0


def re_arrow(why: str | None, w: float) -> str:
    import re
    why = re.sub(r" · 위험 기여 [\d.-]+%", "", why or "")   # 합치기 전 값이라 지운다
    return re.sub(r"→ [\d.]+%", f"→ {w:.1f}%", why)


def asset_allocation(stocks: list[dict], port: dict, cash_pct: float, macro: dict | None, cfg: dict) -> list[dict]:
    """전체 자산 배분: 개별주식(코어·새틀라이트) · 지수 ETF · 단기채/금리형 ETF · 국채 ETF · 현금성."""
    pk = cfg["cash"]["parking"]
    core = sum(s["weight_pct"] for s in stocks if s.get("bucket") in ("코어", "가치주", SEAT))
    sat = sum(s["weight_pct"] for s in stocks if s.get("bucket") == "새틀라이트")
    etf = port.get("index_etf_pct", 0.0)
    # 목표 비중 기준 배분. 분할매수 2·3차 미체결분은 체결 전까지 현금성(CMA)에서 대기한다(안내 문구로 표시).
    split = cfg["strategy"]["entry_split"]
    unfilled = round((core + sat) * (1 - split[0]), 1)
    standby = 0
    kr10 = ((macro or {}).get("kr10y") or {}).get("value")
    dur = kr10 is not None and kr10 >= pk["duration_kr10y"]
    sp = pk["duration_split"] if dur else pk["base_split"]
    rest = cash_pct - standby
    out = [
        {"key": "stocks", "label": "개별주식", "pct": core + sat, "color": "#3182f6",
         "note": f"코어(대형) {core:.1f}% · 새틀라이트(중소형) {sat:.1f}%"},
        {"key": "etf", "label": "지수 ETF (코스피200)", "pct": etf, "color": "#2fca73", "note": "종목 비중 상한으로 남은 주식 몫"},
        {"key": "short_bond", "label": "단기채·금리형 ETF", "pct": rest * sp["short_bond"], "color": "#ffc342", "note": "KOFR·CD금리·단기 국공채 — 매일 이자, 원금 변동 작음"},
        {"key": "gov_bond", "label": "국채 ETF(중장기)", "pct": rest * sp["gov_bond"], "color": "#f59e0b",
         "note": "금리 하락 시 차익" + (f" · 한국 10년물 {kr10:.2f}% ≥ {pk['duration_kr10y']}%라 비중 확대" if dur else "")},
        {"key": "cash", "label": "현금성 (CMA·파킹통장)", "pct": rest * sp["cash"] + standby, "color": "#6b7280",
         "note": f"바로 꺼낼 수 있는 자금 · 분할매수 2·3차 미체결분(최대 {unfilled:.0f}%p)도 체결 전까지 여기서 대기"},
    ]
    for o in out:
        o["pct"] = round(o["pct"], 1)
    return out


def scale_portfolio(port: dict, stocks: list[dict], share: float) -> None:
    """국내·해외로 나눌 때: 한쪽 몫(share)에 맞춰 비중을 줄인다."""
    import re

    def sh(v):
        return round(v * share, 1)
    for s in stocks:
        if s.get("weight_pct"):
            s["weight_pct"] = sh(s["weight_pct"])
            if s.get("weight_why"):
                w = re.sub(r"→ [\d.]+%", f"→ {s['weight_pct']:.1f}%", s["weight_why"])
                s["weight_why"] = re.sub(r"상한 ([\d.]+)%", lambda m: f"상한 {float(m.group(1)) * share:g}%", w)
    for e in port["log"]:
        if e.get("weight_pct"):
            e["weight_pct"] = sh(e["weight_pct"])
    for d in port["sectors"]:
        for x in d["stocks"]:
            x["pct"] = sh(x["pct"])
        d["pct"] = round(sum(x["pct"] for x in d["stocks"]), 1) if d["stocks"] else sh(d["pct"])
    port["index_etf_pct"] = sh(port["index_etf_pct"])


def _closes(s: dict) -> dict:
    if s.get("_closes_fn"):
        return s["_closes_fn"]()
    return {r[0]: r[4] for r in (s.get("_daily") or [])}


def risk_model(picks: list[dict], rm: dict):
    """최근 N일 일간 수익률 공분산(연율, 대각 수축). 자료가 모자라면 (None, codes)."""
    import numpy as np

    codes = [p["code"] for p in picks]
    if len(picks) < 2:
        return None, codes
    cl = [_closes(p) for p in picks]
    dates = sorted(set.intersection(*[set(c) for c in cl])) if all(cl) else []
    n = rm.get("lookback_days", 250)
    dates = dates[-(n + 1):]
    if len(dates) < rm.get("min_days", 120):
        return None, codes
    px = np.array([[c[d] for d in dates] for c in cl], dtype=float)
    ret = np.diff(np.log(px), axis=1)
    S = np.cov(ret) * rm.get("periods_per_year", 252)
    d = rm.get("shrink", 0.3)
    S = (1 - d) * S + d * np.diag(np.diag(S))
    return S, codes


def erc_weights(cov, budgets: list[float], iters: int = 500):
    """위험 기여도 = budgets 비율이 되게 하는 비중(합 1). Spinu식 고정점 반복(감쇠)."""
    import numpy as np

    b = np.array([max(x, 1e-6) for x in budgets], dtype=float)
    b = b / b.sum()
    w = b / np.sqrt(np.diag(cov))
    w = w / w.sum()
    for _ in range(iters):
        m = cov @ w
        nw = b / np.maximum(m, 1e-12)
        nw = nw / nw.sum()
        if np.max(np.abs(nw - w)) < 1e-9:
            w = nw
            break
        w = 0.5 * w + 0.5 * nw
    return [float(x) for x in w]


def portfolio_risk(picks: list[dict], cov, codes: list[str]) -> dict:
    """최종 비중의 주식 부분 예상 변동성(연), 종목별 위험 기여(%), 분산 효과."""
    import numpy as np

    if cov is None or not picks:
        return {"method": "변동성 역가중(시계열 부족)"}
    idx = {c: i for i, c in enumerate(codes)}
    w = np.zeros(len(codes))
    for p in picks:
        if p["code"] in idx:
            w[idx[p["code"]]] = p["weight_pct"] / 100
    tot = w.sum()
    if tot <= 0:
        return {"method": "위험 균형"}
    var = float(w @ cov @ w)
    sd = var ** 0.5
    rc = w * (cov @ w) / var if var > 0 else w * 0
    solo = float(np.sqrt(np.diag(cov)) @ w)
    wn = w / tot
    return {"method": "위험 균형(확신도 가중) · 1년 일간 공분산",
            "vol_pct_total": round(sd * 100, 1),                       # 총자산 기준(현금 0% 변동 가정)
            "vol_pct_equity": round(float((wn @ cov @ wn) ** 0.5) * 100, 1),  # 주식 부분만
            "div_ratio": round(solo / sd, 2) if sd else None,
            "contrib": {c: round(float(rc[i]) * 100, 1) for c, i in idx.items()}}


def _alloc(raw: dict, budget: float, cap: float) -> dict:
    weights = {k: 0.0 for k in raw}
    remaining = {k: v for k, v in raw.items() if v > 0}
    for _ in range(30):
        tot = sum(remaining.values())
        if not remaining or tot <= 0 or budget <= 1e-9:
            break
        over = [k for k, v in remaining.items() if weights[k] + budget * v / tot > cap]
        if not over:
            for k, v in remaining.items():
                weights[k] += budget * v / tot
            break
        for k in over:
            budget -= cap - weights[k]
            weights[k] = cap
            del remaining[k]
    return weights


def cash_policy(index: dict | None, n_green: int, cfg: dict, macro_adj: tuple[int, list[str]] | None = None) -> dict:
    """정률투자(기본 현금) + 코스피 추세 + 절대모멘텀 + 🟢 개수 + 매크로 불안요소."""
    c = cfg["cash"]
    steps = [("정률 기본", c["base_pct"])]
    state, desc = "unknown", "코스피 추세 데이터 없음"
    if index and index.get("ma_short") is not None and index.get("ma_long") is not None:
        a, b = index["last"] > index["ma_short"], index["last"] > index["ma_long"]
        state = "above_both" if a and b else "below_both" if not a and not b else "mixed"
        desc = {"above_both": f"코스피 {c['ma_short']}·{c['ma_long']}일선 위(상승 추세)",
                "mixed": f"코스피 {c['ma_short']}·{c['ma_long']}일선 혼조",
                "below_both": f"코스피 {c['ma_short']}·{c['ma_long']}일선 아래(하락 추세)"}[state]
        steps.append((desc, c["trend_adj"][state]))
    r12 = (index or {}).get("ret_12m")
    if r12 is not None and r12 < 0:
        steps.append((f"절대모멘텀: 코스피 12개월 {r12:+.1f}% < 0", c["abs_momentum_adj"]))
    for rule in c["green_adjust"]:
        if n_green >= rule["min_green"]:
            steps.append((f"🟢 {n_green}종목", rule["adj"]))
            break
    if macro_adj:
        adj, why = macro_adj
        for w in why:
            steps.append((w.split(" (+")[0], int(w.split("(+")[1].split("%")[0]) if "(+" in w else 0))
    total = sum(v for _, v in steps)
    pct = clamp(total, c["min_pct"], c["max_pct"])
    signal = pct
    if c.get("fixed_pct") is not None:      # 사용자가 정한 고정 비중. 신호 값은 참고로만 남긴다
        pct = c["fixed_pct"]
        steps = [("직접 정한 비중(고정)", pct)]
    return {"cash_pct": pct, "signal_pct": signal, "fixed": c.get("fixed_pct") is not None, "trend_state": state, "trend_desc": desc, "n_green": n_green,
            "steps": [{"label": l, "adj": v} for l, v in steps], "rebalance_band_pct": c.get("rebalance_band_pct")}
