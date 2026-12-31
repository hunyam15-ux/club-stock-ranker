# 매수 레이더 (코스피·코스닥 전 종목)

투자모임 구글 시트의 **분석 틀**(투자아이디어 · Risk · 목표가 근거 · 비고: 주가희석요소 및 경영진 Check)을
**코스피·코스닥 전체 종목**에 데이터로 적용해, 현재가 기준으로
🟢 개꿀(적극 매수) / 🟡 분할매수 / ⚪ 관망 / 🔴 비싸다(매수 금지) 등급과 순위를 매기는 정적 웹사이트입니다.

- 메인: **오늘의 TOP 10 픽** 큰 카드(어떤 회사? · 왜 사야 하나 · 리스크 · 목표가·매매) + 전체 순위 표(업종·시장·시총·등급·모임 발표 필터)
- 종목 상세: 회사 개요, 투자아이디어, Risk, 목표가 근거, 체크포인트(희석·경영진), 점수 구성, 지표, 1년 차트, 실적·컨센서스, 매매 전략, (모임 발표 종목이면) 시트 원문 메모
- **마켓맵**: 코스피/코스닥/전체 · 1일~1년 · 등락률/매수 점수 색 전환, 업종별 트리맵(크기=시총), 마우스 올리면 강조·툴팁(스파크라인·등급·업사이드), 클릭하면 상세(모바일은 한 번 탭=미리보기, 두 번=상세), 업종별 등락 막대·시장 체온
- 대시보드 상단: 코스피·코스닥 1년 차트(60·120일선, 호버), 권장 자산 배분 도넛(코어·새틀라이트·현금), 등급 분포 막대(누르면 필터), 불안요소 게이지(1년 범위·경고선)
- 카드·표: 3개월 스파크라인, 점수 구성 막대 · 상세: 총점 게이지, 점수 레이더, 가격 지도(손절~현재가~목표가), 거래량 포함 캔들 차트
- 업종 뷰, 매매 원칙 페이지 · 다크 테마 · 모바일 하단 탭바

> ⚠️ 투자 참고용이며 투자 권유가 아닙니다.

```
collector/      Python 데이터 수집·점수 계산
  universe.py     코스피·코스닥 전체 목록 + 네이버 업종 분류 + 분석 대상 필터
  sheet.py        모임 시트 CSV (모임 발표 종목·메모, 항상 분석에 포함)
  market.py       네이버 지표·일봉, 코스피 추세
  consensus.py    네이버 연간 재무·컨센서스(E)·회사 개요
  dart.py         DART: 확정 실적·부채비율·CB/BW/유상증자·최대주주 (상위 N종목)
  thesis.py       투자아이디어·Risk·목표가 근거·체크포인트 자동 작성, 모델 적정가
  scoring.py      점수·등급·한 줄 근거
  strategy.py     분할매수·손절·익절·비중·현금 비중
  main.py         전체 실행 → site/data/latest.json, site/data/stock/{code}.json
config/
  scoring.yaml    ★ 점수 가중치·등급·목표가 규칙·매매 규칙
  settings.yaml   시트 ID, 분석 대상 필터(시총·거래대금 등)
site/           화면(HTML/JS/CSS, 빌드 불필요)
.github/workflows/update.yml   평일 16:40 KST 자동 갱신 + GitHub Pages 배포
```

배포 주소: https://hunyam15-ux.github.io/club-stock-ranker/

### 종목 선정 프로세스 (보수적)
모임 자료(2026.07 하반기 투자전략, 2026.10 반도체 업데이트)의 점검 항목과
신진오 『전략적 가치투자』의 전략(가치·저변동성·성장·가치 가중·코어&새틀라이트·정률투자·절대모멘텀)을 반영했습니다.

1. **유니버스**: 코스피·코스닥 보통주 중 시총 1,000억↑·거래대금 3억↑ (+모임 발표 종목)
2. **퀄리티 게이트**(가치 함정 회피): 적자, ROE < 5%, 부채비율 > 200%(금융 제외), 잠재 희석 ≥ 10%, 데이터 충족률 < 70% → 최고 ⚪
3. **알파 점수** (config/scoring.yaml `weights`)
   - 업사이드 25: **보수적 목표가** = min(컨센서스 × 0.9, 내재가치)
   - 가치 25: 내재가치(예상 EPS × (1−20%) × 업종 중앙 PER) 대비 **안전마진**, 업종 대비 PER·PBR, Forward PER
   - 성장 15: 예상 EPS·영업이익 성장률
   - 알파 20: **실적 서프라이즈**(분기 영업이익 vs 발표 직전 컨센서스), **신규 수주**(최근 6개월 DART 단일판매·공급계약 공시, 매출 대비 %), **컨센서스 상향**
   - 가격·위험 15: 52주 위치, 3개월 수익률, **저변동성**
   - 데이터가 없는 항목은 30점(보수적)으로 계산
4. **떨어지는 칼날**: 3개월 −30% 이하 + 200일선 아래 + 컨센서스 상향 없음 → 최고 🟡
5. **리스크 감점**(희석·부채·모임 메모 키워드, 최대 30점) · **등급 정원** 🟢20 / 🟡60
6. **포트폴리오**(2026-12-30부터): 국내(시총 1조↑)·미국(500억 달러↑) 대형주를 한 줄로 세운 점수(성장 45 · 추세 25 · 퀄리티 15 · 가치 10 · 안정성 5) 상위 6종목
   + **가치주 자리 2종목**(국내 1·해외 1, 200일선을 보지 않음). 6종목의 비중은 상한 없이 점수 차이대로, 가치주는 10%씩
7. **채권·현금**: 20% 고정 (`cash.fixed_pct`)

알아둘 점
- **실적 서프라이즈**는 발표 *직전*에 저장해 둔 분기 컨센서스와 비교해야 정확해서, 매일 분기 컨센서스를 기록합니다.
  다음 실적 시즌(4분기 실적, 내년 1~2월)부터 실제 값이 나오고, 그전에는 최근 분기 영업이익 YoY를 대리 지표로 씁니다(화면에 "대리" 표시).
- **수주잔고** 자체는 DART 정형 API가 없어, 신규 수주 공시(단일판매·공급계약)로 흐름을 추적합니다. 반도체 장비처럼 수주잔고가 중요한 업종은 분기보고서를 직접 확인하세요.
- 내재가치가 현재가의 4배를 넘으면(이익 급변·일회성) 이상치로 보고 쓰지 않습니다.

## 1. 처음 배포하기 (GitHub Pages, 10분)

1. GitHub에서 새 저장소를 만들고(예: `club-stock-ranker`) 이 폴더 전체를 올립니다.
   ```bash
   cd club-stock-ranker
   git init && git add . && git commit -m "init"
   git branch -M main
   git remote add origin https://github.com/<아이디>/club-stock-ranker.git
   git push -u origin main
   ```
2. **DART API 키 등록**: [opendart.fss.or.kr](https://opendart.fss.or.kr) → 인증키 신청(무료) →
   저장소 **Settings → Secrets and variables → Actions → New repository secret**
   이름 `DART_API_KEY`, 값에 키 입력. (키는 코드에 절대 넣지 않습니다. 없어도 사이트는 동작하고 DART 항목만 N/A)
3. **Pages 켜기**: Settings → Pages → Build and deployment → Source를 **GitHub Actions**로 선택.
4. **첫 수집 실행**: Actions 탭 → `데이터 갱신 및 배포` → **Run workflow**.
   15~25분 뒤 완료되면 주소가 나옵니다: `https://<아이디>.github.io/club-stock-ranker/`

이후에는 **평일 16:40(KST)** 에 자동으로 갱신·배포됩니다.

주의
- 무료 계정의 GitHub Pages는 **공개 저장소**에서만 됩니다. 사이트 URL을 아는 사람은 누구나 볼 수 있고,
  시트의 투자아이디어·Risk 메모도 함께 공개됩니다. 공개를 원치 않으면 Vercel 비밀번호 보호나 비공개 Pages(유료) 등을 쓰세요.
- 시트 공유 설정이 **링크가 있는 모든 사용자: 뷰어** 여야 CSV로 읽힙니다.
- Vercel을 쓰고 싶다면: 저장소를 Vercel에 연결하고 Framework = Other, Output Directory = `site`.
  데이터 갱신은 위 GitHub Actions가 계속 담당(커밋 → Vercel 자동 재배포)하므로 Pages 단계만 빼면 됩니다.

## 2. 로컬 실행

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export DART_API_KEY=발급받은키                          # Windows: set DART_API_KEY=...
python -m collector.main                                # site/data/ 생성 (테스트: --limit 5)
cd site && python -m http.server 8000                   # http://localhost:8000
```

네트워크 없이 화면만 보려면 가짜 데이터로 데모를 만들 수 있습니다(화면에 '데모 데이터' 경고 표시):
```bash
python -m tests.make_demo /tmp/demo && cd /tmp/demo && python -m http.server 8000
```
테스트: `python -m pytest -q`

## 3. 데이터 갱신 방법

| 방법 | 설명 |
|---|---|
| 자동 | 평일 16:40 KST (`.github/workflows/update.yml`의 cron `40 7 * * 1-5`, UTC 기준) |
| 수동 | Actions → `데이터 갱신 및 배포` → Run workflow |
| 시간 변경 | cron 수정. 예) 17:30 KST = `30 8 * * 1-5` |

안전장치
- 시트를 못 읽으면 **즉시 중단**(기존 사이트 그대로 유지, Actions 실패로 표시).
- 현재가를 실시간 원천(네이버/pykrx)에서 못 가져온 종목이 절반을 넘으면 중단.
- 못 가져온 값은 만들어 내지 않고 **N/A**로 표시합니다. 값마다 출처를 기록하고, 화면 상단에 갱신 시각과 시세 기준일이 나옵니다.

데이터 원천과 우선순위

| 항목 | 1순위 | 보조 |
|---|---|---|
| 현재가·등락률 | 네이버 금융 | 일봉 종가 → 시트 현재가 |
| 시총·PER·PBR·배당·52주 고저 | 네이버 금융 | pykrx → 시트 |
| 컨센서스 목표가 | 네이버 증권 컨센서스 | — |
| 매출·영업이익·EPS·ROE·부채비율(확정 3년 + 컨센서스 E) | 네이버 증권 재무 API (`/api/stock/{code}/finance/annual`) | — |
| 확정 실적·부채비율 | DART 단일회사 주요계정 | 네이버 연간 재무 |
| CB·BW·유상증자 | DART 주요사항보고 | — |
| 최대주주 지분 | DART 최대주주 현황 | — |
| 섹터 PER 기준 | 네이버 동종업종 비교 종목들의 PER 중앙값 | 모임 섹터 중앙값 → 전체 중앙값 |
| 코스피 추세 | 네이버 지수 일봉 | — |

알아둘 점
- **컨센서스 상향/하향**: 과거 추정치를 무료로 받을 곳이 없어 매일 `site/data/history/`에 스냅샷을 저장해 비교합니다.
  운영 시작 후 약 15일이 지나야 값이 생기고, 그전에는 N/A로 두고 EPS 성장률만으로 모멘텀을 계산합니다.
- **잠재 희석률**: 최근 3년 CB·BW, 1년 유상증자 *발행 결정* 공시의 '주식총수 대비 비율' 합계입니다.
  이미 전환·상환된 물량을 빼지 않은 보수적 추정이므로 상세 화면의 공시 목록으로 확인하세요.
- 시트의 두 번째 표(발표자/종목명/종목코드 형식)와 해외 종목, 티커가 없는 섹터 행은 제외합니다.
  같은 종목을 여러 번 발표했다면 하나로 합치고, 목표가는 **가장 최근 발표의 목표가**를 씁니다. 메모는 날짜별로 이어 붙입니다.
- ETF(예: SOL 반도체전공정)는 PER·컨센서스가 없어 대부분 N/A → 보통 ⚪(데이터 부족)로 나옵니다.
- 내년(E) 추정치: 네이버는 보통 컨센서스 1개 연도(올해 E)만 줍니다. 내년 E가 없으면 N/A로 두고, 실적 모멘텀은 올해 E EPS 성장률로 계산합니다(화면에 기준 연도 표시).
  FnGuide 종목 페이지는 GitHub Actions 서버에서 "페이지 없음"을 돌려줘 사용하지 않습니다.
- 네이버 API 구조가 바뀌면 해당 항목만 N/A가 됩니다. Actions 로그의 `WARNING` 줄과
  상세 화면 하단의 '수집 실패 항목'을 보고 `market.py`/`consensus.py`의 파서를 고치면 됩니다.

## 4. 점수 가중치·규칙 수정 방법

`config/scoring.yaml`만 수정 → 커밋·푸시 → Actions **Run workflow**(수동 실행해야 새 점수로 다시 계산됩니다).

```yaml
weights:            # 비율로 계산(합이 100일 필요 없음)
  upside: 35        # 업사이드
  valuation: 25     # 섹터 대비 PER·PBR, Forward PER
  momentum: 20      # 내년 EPS 성장률, 컨센서스 변화
  price_position: 20  # 52주 위치, 1M·3M 수익률
grades: {green: 65, yellow: 52, white: 40}   # 등급 컷
upside: {target_source: club_first}           # 모임 목표가 우선 | consensus_first | average
risk: {max_total: 25, dilution_points: 12, debt_points: 8, ...}
strategy: {entry_steps_pct: [0, -5, -10], stop_loss_pct: -8, max_weight_pct: 15, ...}
cash: {base_pct: {above_both: 20, mixed: 35, below_both: 50}, ...}
```

계산 방식 요약
- 각 항목 0~100점(구간 선형). 예: 업사이드 −10% 이하 0점, +50% 이상 100점.
- 총점 = 항목 점수 가중평균 − 리스크 감점(희석·부채비율·시트 Risk/비고의 키워드).
- **N/A 항목은 0점이 아니라 계산에서 빠지고** 나머지 가중치로 다시 나눕니다. 그 대신 데이터 충족률이 60% 미만이면 최고 ⚪.
- 현재가 ≥ 목표가면 점수와 상관없이 🔴.
- 순위는 등급 순 → 같은 등급 안에서 총점 순.
- 권장 비중 ∝ 등급 배수 × 총점 ÷ 60일 변동성, 한 종목 최대 15%, 합계는 (100 − 권장 현금 비중)%.
- 매매 원칙 페이지는 이 설정값을 그대로 읽어 표시하므로 설정을 바꾸면 설명도 함께 바뀝니다.

## 2026-12 추가 기능

| 기능 | 위치 | 비고 |
|---|---|---|
| **재무 품질 관문** — F-스코어, 그레이엄·버핏·린치 21개 기준, 순손실·FCF·부채비율 | `collector/fin_history.py`, `collector/masters.py`, `strategy.quality_gate` | DART 사업보고서 2015~ (하루 호출 예산 안에서 상위 종목부터 채움, `data/fin/` 에 커밋) |
| **보유 유지 가산** (+5점) | `strategy.hold_bonus` | 매일 종목이 바뀌는 회전율 억제 |
| **위험 균형 비중** — 위험 기여 ∝ 확신도, 1년 공분산(대각 30% 수축) | `strategy.erc_weights` | 예상 변동성·분산 효과를 화면에 표시 |
| **백테스트** — 2016~ 월말 리밸런싱, 비용 차감, 설계/검증 기간 분리, 규칙별 비교 | `collector/backtest.py`, `.github/workflows/backtest.yml` | 매주 토요일 + 수동. `KRX_API_KEY` 가 있으면 생존편향 없는 전 종목 |
| **장중 시세(약 10분)** | `collector/live.py`, `.github/workflows/intraday.yml` | `live` 브랜치의 `live.json` 을 화면이 1분마다 읽음 |
| **내 포트폴리오 탭** | `site/data/my_portfolio.json` → `collector/myport.py` | 평가액·손익·추천 대비 차이·리스크 점검 (공개 사이트에 그대로 보임) |
| **초고위험형** — 거래가 많은 미국 50종목 중 12개월 상승률 1~3위, 매달 교체 | `collector/hot.py` → `site/data/backtest_hot.json` | 2017년부터 연 40%대, 1999년부터는 연 20%대·최대 손실 −80%대. 근거와 한계는 `docs/HANDOFF.md` |
| **현인들의 포트폴리오** | `collector/gurus.py` | SEC EDGAR 13F (버핏·파브라이·리루·클라만·애크먼) |

### 연동한 오픈소스 (MCP·스킬)
- [korea-stock-mcp](https://github.com/jjlabsio/korea-stock-mcp) (ISC) — KRX Open API 엔드포인트·인증 방식 → `collector/krx.py`
- [k-skill](https://github.com/NomaDamas/k-skill) (MIT) — `bok-ecos-stats` 의 한국은행 ECOS 호출 방식 → 국고채 3·10년, 기준금리(`collector/macro.py`). 공개 프록시는 자동 대량 수집 금지 조건이 있어 쓰지 않고 공식 API 를 직접 호출
- [day-trader-skill-kr](https://github.com/sinkytiger/day-trader-skill-kr) (MIT) — 대가 점검표 기준·DART 재무 계정 매핑·백테스트 방법(시점 기준 재무, 비용, 생존편향 처리)

- 미국 주식: [sec-edgar-mcp](https://github.com/stefanoamorelli/sec-edgar-mcp) · [yahoo-finance-mcp](https://github.com/Alex2Yang97/yahoo-finance-mcp) 가 쓰는 원자료(SEC EDGAR · 야후 파이낸스)를
  `collector/sec_us.py` · `collector/yahoo_us.py` 가 직접 받습니다. 코드는 가져오지 않았습니다. 회사번호 표는 [edgartools](https://github.com/dgunning/edgartools)(MIT)에 든 SEC 목록에서 만들었습니다.
- 고수익 방식 검증 순서: [Vibe-Trading](https://github.com/HKUDS/Vibe-Trading)(MIT)의 '고르기 → 고정 → 새 기간에서 확인'을 참고했습니다. 코드는 가져오지 않았습니다.
- 키움증권: 공식 도구 [kwcli](https://pypi.org/project/kwcli/) 로 내 PC에서 주문하는 프로그램 → [trader/README.md](trader/README.md)

### GitHub Secrets
`DART_API_KEY`(필수), `KRX_API_KEY`(백테스트 생존편향 제거·공식 시세), `ECOS_API_KEY`(선택 — 없으면 공개 데모 키)
