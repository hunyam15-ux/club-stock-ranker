from collector import masters, sec_us as S


def fact(val, end, filed, start=None, form="10-K"):
    return {"val": val, "end": end, "filed": filed, "form": form, **({"start": start} if start else {})}


def facts():
    """2023·2024 회계연도(12월 결산) 회사: 2024 연차보고서에서 2023 매출을 고쳐 적었고, 4분기는 따로 공시하지 않음"""
    rev, ni, a, e, cl, ca, ocf, cx = [], [], [], [], [], [], [], []
    for y, r, n in ((2021, 900, 60), (2022, 1000, 80), (2023, 1200, 100), (2024, 1500, 150)):
        f = f"{y + 1}-02-10"
        rev.append(fact(r, f"{y}-12-31", f, f"{y}-01-01"))
        ni.append(fact(n, f"{y}-12-31", f, f"{y}-01-01"))
        a.append(fact(2000 + r, f"{y}-12-31", f))
        e.append(fact(1000 + n, f"{y}-12-31", f))
        ca.append(fact(600 + n, f"{y}-12-31", f))
        cl.append(fact(300, f"{y}-12-31", f))
        ocf.append(fact(n * 1.5, f"{y}-12-31", f, f"{y}-01-01"))
        cx.append(fact(20, f"{y}-12-31", f, f"{y}-01-01"))
        for i, (s, en, fl) in enumerate((("01-01", "03-31", "05-01"), ("04-01", "06-30", "08-01"), ("07-01", "09-30", "11-01"))):
            rev.append(fact(r * (0.2 + 0.03 * i), f"{y}-{en}", f"{y}-{fl}", f"{y}-{s}", "10-Q"))
            ni.append(fact(n / 4, f"{y}-{en}", f"{y}-{fl}", f"{y}-{s}", "10-Q"))
        rev.append(fact(r * 0.69, f"{y}-09-30", f"{y}-11-01", f"{y}-01-01", "10-Q"))
        ni.append(fact(n * 0.75, f"{y}-09-30", f"{y}-11-01", f"{y}-01-01", "10-Q"))
    rev.append(fact(1111, "2023-12-31", "2025-02-10", "2023-01-01"))      # 나중에 고쳐 적은 값
    u = lambda L: {"units": {"USD": L}}  # noqa: E731
    return {"cik": 1, "entityName": "T", "facts": {"us-gaap": {
        "Revenues": u(rev), "NetIncomeLoss": u(ni), "Assets": u(a), "StockholdersEquity": u(e), "AssetsCurrent": u(ca), "LiabilitiesCurrent": u(cl),
        "NetCashProvidedByUsedInOperatingActivities": u(ocf), "PaymentsToAcquirePropertyPlantAndEquipment": u(cx)},
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [fact(10, "2025-01-31", "2025-02-10")]}}}}}


def test_parse_uses_first_filed_and_derives_q4():
    d = S.parse(facts())
    assert [r["year"] for r in d["rows"]] == [2021, 2022, 2023, 2024] and d["cur"] == "USD" and d["shares"] == 10
    r23 = d["rows"][2]
    assert r23["revenue"] == 1200 and r23["filed"] == "2024-02-10"        # 고친 1111 이 아니라 처음 공시한 값
    assert r23["liabilities"] == 3200 - 1100 and r23["noncurrent_liabilities"] == r23["liabilities"] - 300 and r23["dps"] == 0
    q4 = next(q for q in d["q"] if q[0] == "2024-12-31")
    assert abs(q4[2] - 1500 * 0.31) < 1e-6 and q4[1] == "2025-02-10"


def test_only_what_was_known_that_day():
    d = S.parse(facts())
    assert [r["year"] for r in S.rows_asof(d, "2025-02-09")] == [2021, 2022, 2023]
    assert S.rows_asof(d, "2025-02-10")[-1]["year"] == 2024
    g = S.growth_asof(d, "2024-12-15")                                     # 그때 최신은 2024년 3분기
    assert abs(g["q_rev_g"] - 0.25) < 1e-6
    assert abs(g["qoq_rev"] - ((1500 * 0.26 / (1500 * 0.20)) ** 0.5 - 1)) < 1e-6
    assert abs(S.ttm_ni(d, "2024-12-15") - (25 + 150 * 0.75)) < 1e-6 and S.ttm_ni(d, "2025-03-01") == 150


def test_ratios_and_checklists():
    d = S.parse(facts())
    r = S.ratios(d, "2025-03-01", 3000.0, 1.0, False, 100.0)
    assert abs(r["ep"] - 150 / 3000) < 1e-9 and abs(r["bp"] - 1150 / 3000) < 1e-9 and r["fscore"]["known"] >= 6 and not r["loss"]
    assert r["masters"]["graham"]["items"][0]["value"].endswith("달러") and r["masters"]["graham"]["items"][0]["ok"] is False
    assert abs(r["fcfy"] - (120 + 150 + 225 - 60) / 3 / 3000) < 1e-9
    assert S.ratios(d, "2025-03-01", 3000.0, None, False)["ep"] is None     # 환율을 모르면 비율은 비운다
    assert S.ratios(None, "2025-03-01", 3000.0, 1.0, False)["ep"] is None
    k = masters.graham(masters.derive(d["rows"]), None)                      # 국내(원)는 그대로
    assert k[0]["rule"] == "매출 1조 원 이상" and k[0]["value"].endswith(" 원")


def test_symbol_and_cik():
    assert S.symbol("BRK.B") == "BRK-B" and S.cik_of("BRK.B") == 1067983


def test_currency_is_the_one_used_every_year():
    js = facts()
    ni = js["facts"]["us-gaap"]["NetIncomeLoss"]["units"]
    ni["TWD"], ni["USD"] = ni["USD"], [x for x in ni["USD"] if x["end"] == "2024-12-31"][:1]      # 달러는 참고용으로 한 해만
    js["facts"]["us-gaap"]["Assets"]["units"]["TWD"] = js["facts"]["us-gaap"]["Assets"]["units"].pop("USD")
    assert S.parse(js)["cur"] == "TWD"


def test_join_old_company_number():
    new = S.parse(facts())
    new["rows"], new["q"] = new["rows"][-1:], new["q"][-2:]
    old = facts()
    old["entityName"] = "EXXON MOBIL CORP"
    d = S.join(old, dict(new), "exxon")
    assert [r["year"] for r in d["rows"]] == [2021, 2022, 2023, 2024] and len({q[0] for q in d["q"]}) == len(d["q"]) == 16
    assert len(S.join(facts(), dict(new), "exxon")["rows"]) == 1       # 이름이 다르면 붙이지 않는다


def test_live_falls_back_to_yahoo_when_filings_are_old(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(S, "STORE", tmp_path)
    d = S.parse(facts())
    d["y"] = {"cur": "TWD", "at": "2026-12-30", "rows": [{"year": 2025, "end": "2025-12-31", "filed": "1900-01-01"}]}
    (tmp_path / "X.json").write_text(json.dumps(d))
    assert S.live("X", "2025-12-30")[1] == "SEC" and S.live("X", "2026-12-30") == ({"cur": "TWD", "rows": d["y"]["rows"], "q": []}, "야후")
    assert S.live("NONE", "2026-12-30") == (None, None)
