"""숫자 선별: 1,200여 종목 → Claude 가 볼 40개 안팎.

공식 점수 하나로 줄을 세우면 한 업종에 몰린다(2027-01-01 기준 반도체 72%). 그래서 서로 다른 관점 여섯 개가
각자 위에서부터 몇 개씩 추천하고, 같은 업종이 너무 많이 들어오지 못하게 한다.
여기서는 '조사할 가치가 있는가'만 본다. 살지 말지는 뒤의 조사와 결정 단계가 정한다.
"""
from __future__ import annotations


def _rank(stocks: list[dict], key: str) -> dict[str, float]:
    """같은 시장 안에서의 순위를 0~100 으로"""
    have = sorted((s[key], s["code"]) for s in stocks if s.get(key) is not None)
    n = max(1, len(have) - 1)
    return {c: i / n * 100 for i, (_, c) in enumerate(have)}


# 이름, 설명, 조건을 통과하면 점수·아니면 None. p = 사이트가 계산한 항목별 점수(같은 시장 안 0~100), r = 이익 전망 변화 순위
LENSES = {
    "growth": ("성장 대비 싼 종목", "이익이 크게 느는데 값이 비싸지 않음",
               lambda s, p, r: p["growth"] * .7 + p["value"] * .3 if p["growth"] >= 70 and p["value"] >= 35 else None),
    "revision": ("이익 전망이 오르는 종목", "증권사들이 이익 추정치를 올리는 중",
                 lambda s, p, r: r * .6 + p["growth"] * .4 if (s["rev"] or 0) > 0 and r >= 70 and p["growth"] >= 50 else None),
    "quality": ("튼튼하고 덜 흔들리는 종목", "돈을 잘 벌고 주가 변동이 작음",
                lambda s, p, r: p["quality"] * .6 + p["low_vol"] * .2 + p["value"] * .2 if p["quality"] >= 65 and p["low_vol"] >= 40 else None),
    "value": ("튼튼한데 싼 종목", "재무가 괜찮은데 이익·자산에 비해 쌈",
              lambda s, p, r: p["value"] * .7 + p["quality"] * .3 if p["value"] >= 65 and p["quality"] >= 50 else None),
    "trend": ("실적과 주가가 같이 오르는 종목", "이익이 늘고 주가도 오르는 중",
              lambda s, p, r: p["trend"] * .6 + p["growth"] * .4 if p["trend"] >= 70 and p["growth"] >= 55 else None),
    "rebound": ("실적은 좋은데 주가가 빠진 종목", "이익 전망은 그대로인데 3개월 동안 15% 넘게 내림",
                lambda s, p, r: p["growth"] * .4 + p["quality"] * .3 + p["value"] * .3
                if (s["ret_3m"] or 0) <= -15 and p["growth"] >= 60 and p["quality"] >= 50 and (s["rev"] or 0) >= 0 else None),
}


def eligible(s: dict, cfg: dict) -> bool:
    """조사 대상: 지금도 앞으로도 흑자이고, 국내는 시총 1조 원 이상에 재무 관문을 통과한 종목"""
    if not s["profit"] or not s["pick"]:
        return False
    return s["market"] == "US" or ((s["mcap_eok"] or 0) >= cfg["min_mcap_eok"] and not s["gate"])


def build(stocks: dict[str, dict], cfg: dict) -> tuple[list[dict], dict]:
    """고른 종목(각각 lenses 가 붙는다)과 단계별 종목 수"""
    pool = [s for s in stocks.values() if eligible(s, cfg)]
    out = []
    for mk in ("KR", "US"):
        side = [s for s in pool if s["market"] == mk]
        rev = _rank(side, "rev")
        hits: dict[str, dict] = {}
        for key, (_, _, fn) in LENSES.items():
            scored = [(v, s) for s in side if (v := fn(s, s["pick"], rev.get(s["code"], 0))) is not None]
            scored.sort(key=lambda x: (-x[0], x[1]["code"]))
            sect: dict[str, int] = {}
            taken = 0
            for v, s in scored:
                if taken == cfg["per_lens"]:
                    break
                if sect.get(s["sector"], 0) >= cfg["per_sector_lens"]:
                    continue
                sect[s["sector"]] = sect.get(s["sector"], 0) + 1
                taken += 1
                h = hits.setdefault(s["code"], {"s": s, "lenses": [], "best": 0})
                h["lenses"].append(key)
                h["best"] = max(h["best"], v)
        sect, n = {}, 0
        for h in sorted(hits.values(), key=lambda h: (-len(h["lenses"]), -h["best"], h["s"]["code"])):
            s = h["s"]
            if n == cfg["per_market"]:
                break
            if sect.get(s["sector"], 0) >= cfg["per_sector"]:
                continue
            sect[s["sector"]] = sect.get(s["sector"], 0) + 1
            n += 1
            out.append({**s, "lenses": h["lenses"]})
    return out, {**{k.lower(): sum(s["market"] == k for s in stocks.values()) for k in ("KR", "US")}, "eligible": len(pool), "shortlist": len(out)}
