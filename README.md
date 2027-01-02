# 매수 레이더 (AI 종목 리서치 · 코스피·코스닥 전 종목)

**Claude가 실적 발표·공시·뉴스를 찾아 읽고 국내·미국 종목을 고릅니다.** 고른 이유, 걱정, 사는 방법을 출처와 함께 보여 줍니다.
이 폴더에서 Claude에게 물어보면 조사해서 이 저장소에 올리고, 사이트가 그 결과를 보여 줍니다. Claude API는 쓰지 않습니다.
첫 화면의 포트폴리오는 AI가 고른 종목을 먼저 담고, 남은 자리를 숫자로만 계산한 점수(🟢 매수 후보 / 🟡 관심 / ⚪ 관망 / 🔴 비쌈)로 채웁니다.
AI가 고른 종목도 다른 종목과 같은 점수표에 같은 점수로 들어 있고, AI는 그 점수표 위에서부터 조사합니다.

- **오늘**(첫 화면): 포트폴리오 세 가지. **기본형**(AI 추천 + 점수 상위 종목 + 채권·현금 20%), **고수익형**(나스닥 2배 + 기본형 종목), **초고수익형**(지금 살 미국 3종목: 이유·주의점·수량·손절가. AI가 조사하고 '기다리기'로 한 종목은 절반만, '피하기'로 한 종목은 뺌)
- **리서치**: 궁금한 종목이나 주제로 Claude에게 보낼 문장 만들기, 지난 조사와 출처, 추천 성적 → [docs/RESEARCH.md](docs/RESEARCH.md)
- **점수표**(첫 화면)와 순위(국내·해외): 작은 회사까지 한 줄로 세운 점수. 깎인 점수와 AI의 의견을 함께 표시. 업종·시장·시총·등급 필터
- 종목 상세: 회사 개요, 투자아이디어, Risk, 목표가 근거, 체크포인트(희석·경영진), 점수를 깎는 조건, 점수 구성, 지표, 1년 차트, 실적·컨센서스, 매매 전략
- **테마·단타**, **마켓맵**(업종별 트리맵), 업종 뷰, 내 포트폴리오 · 다크 테마 · 모바일 하단 탭바

> ⚠️ 투자 참고용이며 투자 권유가 아닙니다.

```
collector/      Python 데이터 수집·점수 계산
  universe.py     코스피·코스닥 전체 목록 + 네이버 업종 분류 + 분석 대상 필터
  sheet.py        모임 시트 CSV (지금은 꺼 둠: config/settings.yaml 의 sheet.enabled)
  market.py       네이버 지표·일봉, 코스피 추세
  consensus.py    네이버 연간 재무·컨센서스(E)·회사 개요
  dart.py         DART: 확정 실적·부채비율·CB/BW/유상증자·최대주주 (상위 N종목)
  thesis.py       투자아이디어·Risk·목표가 근거·체크포인트 자동 작성, 모델 적정가
  scoring.py      1차 점수(성장·실적·수주 등 부품)와 재무 경고
  strategy.py     ★ 종목 점수(pick_scores)·깎는 조건(checks)·등급(unify)·포트폴리오·비중·현금 비중, 분할매수·손절·익절
  aipicks.py      AI 추천을 기본형에 얼마나 담고, 무엇을 담지 않을지. 점수표의 등급 자리에 AI의 의견 적기
  us.py hot.py    미국 종목 점수 / 초고수익형(지금 살 종목 + 백테스트)
  main.py         전체 실행 → site/data/latest.json, site/data/stock/{code}.json
research/       AI 리서치: 할 일 적어 주기 → Claude가 적은 조사·검토·결정의 근거 검사 → site/data/research/
.claude/skills/stock-research/   Claude가 종목을 조사해서 올리는 순서
CLAUDE.md       이 폴더에서 일하는 Claude가 먼저 읽는 안내
config/
  scoring.yaml    ★ 점수 가중치·등급·목표가 규칙·매매 규칙
  research.yaml   ★ AI 리서치: 조사할 종목 수·검색 횟수·이해관계 목록
  settings.yaml   모임 시트 켜기/끄기, 분석 대상 필터(시총·거래대금 등)
site/           화면(HTML/JS/CSS, 빌드 불필요)
.github/workflows/update.yml   평일 16:40 · 화~토 06:23 KST 자동 갱신 + GitHub Pages 배포
```

배포 주소: https://hunyam15-ux.github.io/club-stock-ranker/

### 점수와 포트폴리오 (2027-01-01부터 점수는 하나)
화면의 점수·등급·순위, 포트폴리오, AI가 조사하는 순서가 모두 `strategy.selection`의 점수 하나를 씁니다. 등급과 담지 않는 이유는 같은 함수(`strategy.blocked`)에서 나오므로, 담은 종목이 '비쌈'이나 '관망'으로 보이는 일은 없습니다.
AI가 고른 종목도 같은 점수표에 들어 있습니다. 등급 자리에는 AI의 의견('AI 추천' · 'AI 기다리기' · 'AI가 뺌')이 나오고, 점수와 순위는 그대로입니다.

1. **후보**: 코스피·코스닥 보통주 중 시총 1,000억↑·거래대금 3억↑, 미국은 시총 100억 달러↑
2. **점수**: 성장 45 · 추세 25 · 퀄리티 15 · 가치 10 · 안정성 5. 큰 회사(국내 1조↑, 미국 500억 달러↑)끼리 줄을 세운 순위이고, 작은 회사는 그 줄에 끼워 넣었을 때의 자리로 잽니다. 자료가 없는 항목은 30점.
3. **깎는 점수**: 조건에 안 맞아도 빼지 않고 벗어난 만큼만 깎습니다(`strategy.selection.minus`).
   - 작은 회사: 시총이 위 기준에서 절반으로 작아질 때마다 10점(최대 20점)
   - 비싼 가격: 가치 점수가 40점에서 모자란 만큼(국내만)
   - 목표가: 10% 깎은 목표가(지주사는 20% 더)까지 남은 폭이 10%에서 모자란 1%마다 0.5점(최대 20점)
   - 꺾인 주가: 200일 평균보다 1% 낮을 때마다 1점(최대 10점)
4. **기본형 8종목**(같은 그룹은 1개)
   - 먼저 가장 최근 AI 추천에서 '나눠서 사기'로 고른 종목: 확신이 높으면 15%, 보통 10%, 낮으면 5%
   - 남은 자리는 55점 이상인 종목을 국내·미국 한 줄로 세워 점수가 높은 순으로. 비중은 상한 없이 점수 5점 차이마다 약 2.7배
   - AI가 기다리기로 했거나 조사하고 고르지 않은 종목은 점수가 높아도 담지 않습니다. 자세한 규칙은 [docs/RESEARCH.md](docs/RESEARCH.md)
5. **채권·현금**: 20% 고정 (`cash.fixed_pct`)

알아둘 점
- **실적 서프라이즈**는 발표 *직전*에 저장해 둔 분기 컨센서스와 비교해야 정확해서, 매일 분기 컨센서스를 기록합니다.
  다음 실적 시즌(4분기 실적, 내년 1~2월)부터 실제 값이 나오고, 그전에는 최근 분기 영업이익 YoY를 대리 지표로 씁니다(화면에 "대리" 표시).
- **수주잔고** 자체는 DART 정형 API가 없어, 신규 수주 공시(단일판매·공급계약)로 흐름을 추적합니다. 이미 낸 공시를 고친 것([기재정정])은 새 수주로 세지 않습니다. 반도체 장비처럼 수주잔고가 중요한 업종은 분기보고서를 직접 확인하세요.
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

이후에는 **평일 16:40과 화~토 06:23(KST)** 에 자동으로 갱신·배포됩니다.

주의
- 무료 계정의 GitHub Pages는 **공개 저장소**에서만 됩니다. 사이트 URL을 아는 사람은 누구나 볼 수 있고,
  모임 시트를 켜면 시트의 투자아이디어·Risk 메모도 함께 공개됩니다. 공개를 원치 않으면 Vercel 비밀번호 보호나 비공개 Pages(유료) 등을 쓰세요.
- 모임 시트를 켤 때는 공유 설정이 **링크가 있는 모든 사용자: 뷰어** 여야 CSV로 읽힙니다.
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
| 자동 | 평일 16:40 KST(국내 장 마감 뒤)와 화~토 06:23 KST(미국 장 마감 뒤). `.github/workflows/update.yml`의 cron, UTC 기준. GitHub 사정으로 몇 시간 늦거나 빠지면 장중 시세 작업(`intraday.yml`)이 시작·끝에 확인하고 대신 부름 |
| 수동 | Actions → `데이터 갱신 및 배포` → Run workflow |
| 시간 변경 | cron 수정. 예) 17:30 KST = `30 8 * * 1-5` |

안전장치
- 모임 시트를 켰는데 못 읽으면 **즉시 중단**(기존 사이트 그대로 유지, Actions 실패로 표시).
- 현재가를 실시간 원천(네이버/pykrx)에서 못 가져온 종목이 절반을 넘으면 중단.
- 못 가져온 값은 만들어 내지 않고 **N/A**로 표시합니다. 값마다 출처를 기록하고, 화면 상단에 갱신 시각과 시세 기준일이 나옵니다.

데이터 원천과 우선순위

| 항목 | 1순위 | 보조 |
|---|---|---|
| 현재가·등락률 | 네이버 금융 | 일봉 종가 |
| 시총·PER·PBR·배당·52주 고저 | 네이버 금융 | pykrx |
| 컨센서스 목표가 | 네이버 증권 컨센서스 | — |
| 매출·영업이익·EPS·ROE·부채비율(확정 3년 + 컨센서스 E) | 네이버 증권 재무 API (`/api/stock/{code}/finance/annual`) | — |
| 확정 실적·부채비율 | DART 단일회사 주요계정 | 네이버 연간 재무 |
| CB·BW·유상증자 | DART 주요사항보고 | — |
| 최대주주 지분 | DART 최대주주 현황 | — |
| 섹터 PER 기준 | 네이버 동종업종 비교 종목들의 PER 중앙값 | 전체 중앙값 |
| 코스피 추세 | 네이버 지수 일봉 | — |

알아둘 점
- **컨센서스 상향/하향**: 과거 추정치를 무료로 받을 곳이 없어 매일 `site/data/history/`에 스냅샷을 저장해 비교합니다.
  운영 시작 후 약 15일이 지나야 값이 생기고, 그전에는 N/A로 두고 EPS 성장률만으로 모멘텀을 계산합니다.
- **잠재 희석률**: 최근 3년 CB·BW, 1년 유상증자 *발행 결정* 공시의 '주식총수 대비 비율' 합계입니다.
  이미 전환·상환된 물량을 빼지 않은 보수적 추정이므로 상세 화면의 공시 목록으로 확인하세요.
- 모임 시트를 켰을 때: 시트의 두 번째 표(발표자/종목명/종목코드 형식)와 해외 종목, 티커가 없는 섹터 행은 제외합니다.
  같은 종목을 여러 번 발표했다면 하나로 합치고, 목표가는 **가장 최근 발표의 목표가**를 씁니다. 메모는 날짜별로 이어 붙입니다.
- ETF(예: SOL 반도체전공정)는 PER·컨센서스가 없어 대부분 N/A → 보통 ⚪(데이터 부족)로 나옵니다.
- 내년(E) 추정치: 네이버는 보통 컨센서스 1개 연도(올해 E)만 줍니다. 내년 E가 없으면 N/A로 두고, 실적 모멘텀은 올해 E EPS 성장률로 계산합니다(화면에 기준 연도 표시).
  FnGuide 종목 페이지는 GitHub Actions 서버에서 "페이지 없음"을 돌려줘 사용하지 않습니다.
- 네이버 API 구조가 바뀌면 해당 항목만 N/A가 됩니다. Actions 로그의 `WARNING` 줄과
  상세 화면 하단의 '수집 실패 항목'을 보고 `market.py`/`consensus.py`의 파서를 고치면 됩니다.

## 4. 점수 가중치·규칙 수정 방법

`config/scoring.yaml`만 수정해 커밋·푸시하면 다시 계산해서 배포합니다. 값마다 설명이 주석으로 달려 있습니다.

```yaml
strategy:
  selection:
    version: "2027-01-01-one-table"   # 고르는 규칙을 바꾸면 이 값도 바꾼다(그날은 보유 가산 없이 새로 고름)
    weights: {quality: 15, value: 10, growth: 45, trend: 25, low_vol: 5}
    min_mcap_eok: 10000        # 큰 회사의 기준(1조 원)
    minus:                     # 조건에서 벗어난 만큼 깎는 점수. per = 1만큼 벗어날 때 깎는 점수, max = 최대
      size: {big: 10000, per: 10, max: 20}   # 시총이 절반으로 작아질 때마다 10점
      value: {need: 40, per: 1, max: 40}     # 가치 점수가 40점에서 모자란 만큼
      target: {need: 10, per: 0.5, max: 20}  # 목표가까지 남은 폭이 10%에서 모자란 만큼
      trend: {per: 1, max: 10}               # 200일 평균보다 낮은 만큼
    min_score: 55              # 이 점수가 안 되면 담지 않음
    focus: {temperature: 5}    # 작을수록 1등에 몰아줌
  ai_picks:                    # AI 추천을 먼저 담는 규칙
    enabled: true              # false 면 모든 자리를 점수로 채움
    seats: {high: 1.5, mid: 1, low: 0.5}   # 확신에 따라 차지하는 자리 수(한 자리 = 주식 80% ÷ 8종목)
    max_age_days: 90           # 이보다 오래된 추천은 담지 않음
cash: {fixed_pct: 20}
overseas: {min_mcap_busd: 10, big_mcap_busd: 50}   # 미국: 100억 달러 이상이 후보, 500억 달러가 큰 회사의 기준
```

- 파일 위쪽의 `quality`~`risk`는 **1차 점수**입니다. 성장·실적·수주 점수가 포트폴리오 점수의 '성장' 재료로 들어가고, 어느 종목부터 DART를 조회할지 정하는 데 씁니다. 화면에는 나오지 않습니다.
- 규칙을 바꾸기 전에 `backtest.variants`에 비교할 안을 적고 백테스트를 돌려 보세요.
- 초고수익형의 규칙은 `collector/hot.py` 맨 위 상수, 종목 배경 메모는 `config/hot_notes.yaml`입니다.

## 2026-12 추가 기능

| 기능 | 위치 | 비고 |
|---|---|---|
| **재무 품질 관문** — F-스코어, 그레이엄·버핏·린치 21개 기준, 순손실·FCF·부채비율 | `collector/fin_history.py`, `collector/masters.py`, `strategy.quality_gate` | DART 사업보고서 2015~ (하루 호출 예산 안에서 상위 종목부터 채움, `data/fin/` 에 커밋) |
| **보유 유지 가산** (+5점) | `strategy.hold_bonus` | 매일 종목이 바뀌는 회전율 억제 |
| **위험 균형 비중** — 위험 기여 ∝ 확신도, 1년 공분산(대각 30% 수축) | `strategy.erc_weights` | 예상 변동성·분산 효과를 화면에 표시 |
| **백테스트** — 2016~ 월말 리밸런싱, 비용 차감, 설계/검증 기간 분리, 규칙별 비교 | `collector/backtest.py`, `.github/workflows/backtest.yml` | 매주 토요일 + 수동. `KRX_API_KEY` 가 있으면 생존편향 없는 전 종목 |
| **장중 시세(약 10분)** | `collector/live.py`, `.github/workflows/intraday.yml` | `live` 브랜치의 `live.json` 을 화면이 1분마다 읽음 |
| **내 포트폴리오 탭** | `site/data/my_portfolio.json` → `collector/myport.py` | 평가액·손익·기본형과의 차이·리스크 점검 (공개 사이트에 그대로 보임) |
| **초고수익형** — 거래가 많은 미국 50종목 중 9~13개월 상승률 상위 3종목, 매주 확인·손절 −20% | `collector/hot.py` → `meta.hot`, `site/data/backtest_hot.json` | 지금 살 종목·이유·주의점·수량. 조건을 흔든 3,240가지의 가운데 값이 연 47.5%(2017년~), 1999~2017년은 연 20% 안팎·최대 손실 −70%대. 근거와 한계는 `docs/HANDOFF.md` |
| **현인들의 포트폴리오** | `collector/gurus.py` | SEC EDGAR 13F (버핏·파브라이·리루·클라만·애크먼) |

### 연동한 오픈소스 (MCP·스킬)
- [korea-stock-mcp](https://github.com/jjlabsio/korea-stock-mcp) (ISC) — KRX Open API 엔드포인트·인증 방식 → `collector/krx.py`
- [k-skill](https://github.com/NomaDamas/k-skill) (MIT) — `bok-ecos-stats` 의 한국은행 ECOS 호출 방식 → 국고채 3·10년, 기준금리(`collector/macro.py`). 공개 프록시는 자동 대량 수집 금지 조건이 있어 쓰지 않고 공식 API 를 직접 호출
- [day-trader-skill-kr](https://github.com/sinkytiger/day-trader-skill-kr) (MIT) — 대가 점검표 기준·DART 재무 계정 매핑·백테스트 방법(시점 기준 재무, 비용, 생존편향 처리)

- 미국 주식: [sec-edgar-mcp](https://github.com/stefanoamorelli/sec-edgar-mcp) · [yahoo-finance-mcp](https://github.com/Alex2Yang97/yahoo-finance-mcp) 가 쓰는 원자료(SEC EDGAR · 야후 파이낸스)를
  `collector/sec_us.py` · `collector/yahoo_us.py` 가 직접 받습니다. 코드는 가져오지 않았습니다. 회사번호 표는 [edgartools](https://github.com/dgunning/edgartools)(MIT)에 든 SEC 목록에서 만들었습니다.
- 고수익 방식 검증 순서: [Vibe-Trading](https://github.com/HKUDS/Vibe-Trading)(MIT)의 '고르기 → 고정 → 새 기간에서 확인'을 참고했습니다. 코드는 가져오지 않았습니다.
- AI 리서치의 역할 구조(조사 → 반박 → 검토 → 결정): 같은 [Vibe-Trading](https://github.com/HKUDS/Vibe-Trading)의 투자위원회 흐름을 참고했습니다. 코드와 지시문은 새로 썼습니다.
- 키움증권: 공식 도구 [kwcli](https://pypi.org/project/kwcli/) 로 내 PC에서 주문하는 프로그램 → [trader/README.md](trader/README.md)

### GitHub Secrets
`DART_API_KEY`(필수), `KRX_API_KEY`(백테스트 생존편향 제거·공식 시세), `ECOS_API_KEY`(선택 — 없으면 공개 데모 키)
