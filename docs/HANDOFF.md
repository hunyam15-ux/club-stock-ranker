# 매수 레이더 — 인수인계 / 다른 프로젝트 응용 가이드

저장소: https://github.com/hunyam15-ux/club-stock-ranker · 사이트: https://hunyam15-ux.github.io/club-stock-ranker/
스프레드시트(Claude Sheets): https://claude.ai/artifact/RubUfHbB5n6y33bG1ewzrY
마지막 정리: 2026-12-26

## 1. 지금 구조 (한 장 요약)

```
GitHub Actions (cron)
 ├ update.yml    평일 16:40 KST  수집 → 점수 → 포트폴리오 → 정적 JSON → GitHub Pages 배포
 ├ intraday.yml  평일 장중 10분   전 종목 현재가 → 'live' 브랜치 live.json (사이트가 1분마다 읽음)
 └ backtest.yml  토요일          DART 재무 이력 보충 → 2016~ 월말 백테스트 → backtest.json 커밋
collector/ (파이썬)  →  site/data/*.json  →  site/ (바닐라 JS 정적 SPA, 다크 토스 스타일)
```

| 층 | 파일 | 하는 일 | 다른 프로젝트에 재사용 |
|---|---|---|---|
| 수집 | `util.py` `universe.py` `market.py` `consensus.py` | 네이버 모바일 API·fchart 일봉·재무·컨센서스 | ★ 국내 종목이면 그대로 |
| 공시 | `dart.py` `fin_history.py` | DART 단일계정·전체재무(2015~, 시점 기준)·희석·수주 | ★ 그대로 |
| 공식 데이터 | `krx.py` `macro.py` | KRX Open API, FRED, 한국은행 ECOS | ★ 그대로 |
| 판단 | `scoring.py` `thesis.py` `masters.py` `groups.py` | 점수(업사이드·가치·성장·알파·가격위험), 대가 점검표, F-스코어, 지주사·그룹 | ◎ 가중치만 `config/scoring.yaml` |
| 포트폴리오 | `strategy.py` | 품질 관문, 코어/새틀라이트, 그룹·섹터 분산, 보유 유지 가산, 위험 균형(ERC) 비중, 현금 정책 | ★ 자산만 바꾸면 그대로 |
| 검증 | `backtest.py` | 시점 기준 재무, 비용·세금, 규칙 빼보기 비교, 설계/검증 기간 | ★ |
| 개인화 | `myport.py` `gurus.py` | 내 포트폴리오 리스크 점검, 13F 현인 포트폴리오 | ◎ |
| 화면 | `site/app.js` `viz.js` `style.css` | 링 차트, 트리맵, 라인/캔들, 툴팁, 실시간 배지 | ★ 디자인 시스템처럼 재사용 |

설정은 전부 `config/scoring.yaml`(점수·전략·백테스트)과 `config/settings.yaml`(유니버스·수집).
비밀값은 GitHub Secrets 만: `DART_API_KEY`(필수) · `KRX_API_KEY`(생존편향 없는 백테스트) · `ECOS_API_KEY`(선택).

## 2. 원칙 (응용해도 지킬 것)
- 숫자를 지어내지 않는다: 못 받으면 N/A + 기준 시각.
- 판단 근거를 화면에 남긴다: 편입/제외 이유, 비중 근거, 점검표 항목별 값.
- 규칙을 바꾸면 백테스트의 '검증 기간' 숫자로 판단한다(설계 기간에 맞추면 과최적화).
- 키는 코드·파일·채팅에 두지 않는다.
- 공개 사이트(GitHub Pages)는 누구나 볼 수 있다 — 개인 자료는 그 점을 알고 올린다.

## 3. 응용 아이디어와 바꿀 곳

| 새 프로젝트 | 바꿀 곳 | 그대로 쓰는 곳 |
|---|---|---|
| 미국 주식 랭킹 | 수집(SEC XBRL·Yahoo 등), `fin_history` 계정 매핑 | 점수 틀, `masters`, `strategy`, `backtest`, 화면 |
| ETF·자산배분 대시보드 | 유니버스=ETF, 점수=추세·변동성·비용 | `strategy`(위험 균형·현금 정책), `backtest`, 링 차트 |
| 배당주 / 연금 포트폴리오 | 점수 가중치(배당 지속성·FCF), 관문 | 거의 전부 |
| 다른 투자모임 | `config` 의 시트 ID·가중치 | 전부 |
| 주식 외 랭킹(부동산·코인·중고차 등) | 수집·점수 정의 | 구조(cron→JSON→정적 사이트), `viz.js`, 근거 표시 방식 |

## 4. 남은 일 (2026-12-26 기준)
- 사용자 보유 종목을 `site/data/my_portfolio.json` 에 입력(형식은 파일·화면 안내 참고) → 4번 탭 활성화.
- `KRX_API_KEY` 등록 → 다음 백테스트부터 상장폐지 종목 포함.
- DART 재무 이력: 971종목 중 823종목 확보, 매일 자동 보충.
- 13F: GitHub 서버에서 SEC 가 403 → `site/data/gurus_seed.json`(2026년 3분기 값) 사용 중. 분기마다(2월·5월·8월·11월 중순) 갱신 필요.
- 백테스트 결과(2026-12-25): 우리 방식 연 8.7% / 최대 낙폭 −28% vs 코스피 9.4% / −38%. 동일 비중이 위험 균형보다 약간 나았음 → 비중 방식은 재검토 후보.

## 5. 새 대화에서 시작할 때
이 저장소를 연결하고 이 파일(`docs/HANDOFF.md`)부터 읽게 한 뒤, 만들 것을 한 줄로 말하면 된다.

## 2026-12-29 변경 요약
- 홈 화면: 원 하나 + 종목 한 줄 목록, 나머지는 접이식.
- 국내 선정: 후보군(시총 1조+) 안의 상대 점수(`strategy.selection`), 코어 3 + 새틀라이트 1.
- 해외: `collector/us.py` (네이버 worldstock API) → `site/data/us.json`(배포본에만), `portfolio.json.us`. 설정 `overseas` (비중 50%, 시총 500억 달러+, 4종목).
  실패하면 해외 몫 전체가 S&P500 ETF 로 대체된다. 가격은 달러. SEC 는 GitHub 서버를 막아 현금흐름·부채는 없음 → F-스코어 미적용.
  포트폴리오 변동성은 각 시장 현지통화 일간 수익률 기준이라 환율 변동은 빠져 있고, 시차 때문에 상관은 실제보다 낮게 잡힌다.
- 백테스트는 국내만.

## 2026-12-29 (밤) 성장 중심 · 점수 집중형으로 전환 (사용자 요청)
- 채권·현금 20% 고정(`cash.fixed_pct`), 종목·업종·목표가·재무 제한 없음. 같은 그룹 1종목 규칙만 유지.
- 점수: 성장 45 · 추세 25 · 퀄리티 15 · 가치 10 · 안정성 5. 추세 = 12-1개월과 최근 3개월의 평균.
- 해외 성장 = 최근 분기 매출(전년비·전분기비) + 애널리스트 기대 상승률(이익 추정치는 못 받음). 없는 자료는 30점.
- 비중: `selection.focus`(softmax, temperature 5점). 국내·해외를 `strategy.merge_focus` 로 한 줄로 세워 상위 8종목. 해외 실패 시 어제 해외 몫만큼 S&P500 ETF.
- 되돌리려면 `backtest.variants` 의 `balanced` 에 적힌 값이 직전 설정이다.

## 2026-12-30 갈아타기·변곡점
- `selection.cycle_exit: true` — 200일 평균 아래 종목은 담지 않음(국내 백테스트는 10개월 평균). 통과 종목이 8개보다 적으면 빈자리는 코스피200 ETF.
- `collector/backtest_us.py` → `site/data/backtest_us.json`: 미국 시총 상위 100(시점 근사)에서 추세·안정성만으로 선정. 과거 재무는 없음.
- 분기·연 교체는 시작 달을 모두 돌려 가운데 값을 대표로, 최저~최고를 `range` 로 남긴다(교체 시점 운을 보이기 위해).
