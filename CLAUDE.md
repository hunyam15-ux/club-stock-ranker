# 매수 레이더 (club-stock-ranker)

숫자로 잰 점수와 AI가 조사한 점수를 섞어 포트폴리오를 짜서 보여 주는 사이트: https://hunyam15-ux.github.io/club-stock-ranker/

## 일하는 방식

저장소 주인이 Claude에게 말로 부탁하면, Claude가 해서 GitHub `main`에 올리고 사이트에서 확인한다. Claude API는 쓰지 않는다(2027-01-01 결정).
개발 용어 없이 쉬운 말로 짧게 답하고, 무엇이 바뀌었는지와 볼 주소를 알려 준다.

- 종목을 묻거나 추천을 새로 뽑아 달라고 하면 `stock-research` 스킬(`.claude/skills/stock-research/SKILL.md`)대로 조사해서 올린다.
- 화면, 점수, 자료를 고쳐 달라고 하면 고치고 시험한 뒤 올린다.
- 첫 화면은 포트폴리오다. 기본형은 점수가 높은 순서로만 담는다. 점수 = 기본점수와 AI 점수의 평균(2027-01-02 결정, 계산은 `docs/RESEARCH.md` 3번). 그래서 조사를 올리면 기본형과 `trader/`의 모의투자 대상도 바뀐다.
- 점수표는 하나다. 기본점수는 성장·주가 흐름·퀄리티·가치 네 항목이고 작은 회사만 깎는다. 비싼 가격·목표가·200일선으로는 깎지 않는다(2027-01-02 결정). AI가 조사할 종목은 아직 조사하지 않은 종목을 점수표 위에서부터 정한다.

## 고치고 올릴 때

1. 시작할 때 `git fetch origin main` 하고 `origin/main`에 맞춘다. 사이트가 하루에 몇 번씩 스스로 커밋한다.
2. 코드를 고쳤으면 `.venv`의 파이썬으로 `python -m pytest -q`를 돌린다. 시험이 실패한 채로 올리면 매일 하는 자료 갱신이 멈춘다(`update.yml`이 시험부터 돌린다).
3. `site/`의 html·js·css, `config/`, `collector/`, `site/data/research/`를 올리면 자료를 새로 모아 배포한다. 30분쯤 걸린다. 조사 보고서는 그 전에도 몇 분이면 보이지만 기본형은 배포가 끝나야 바뀐다.
4. 배포가 도는 변경을 올렸으면 '데이터 갱신 및 배포'가 성공했는지 끝까지 본다(https://github.com/hunyam15-ux/club-stock-ranker/actions, 로그인 없이 보인다). GitHub는 리눅스와 파이썬 3.12로 시험을 다시 돌려서, 윈도우에서 통과한 시험도 실패할 수 있다(폴더 안 파일 순서가 다르다). `tests/`만 고쳐 올리면 바로 돌지 않고 다음 갱신 때 돈다.
5. 커밋 글쓴이는 `Claude <noreply@anthropic.com>`, 제목은 한국어로 쓴다.

파이썬이나 git이 안 잡힐 때는 스킬의 '준비'를 본다.

## 지킬 것

- 숫자를 지어내지 않는다. 못 받은 값은 N/A로 두고 기준 시각과 출처를 보여 준다.
- 공개 저장소다. 키, 비밀번호, 이메일은 올리지 않는다(키는 GitHub Secrets에만 둔다). 보유 종목과 수량은 누구나 볼 수 있게 된다는 것을 먼저 알리고, 주인이 좋다고 할 때만 `site/data/my_portfolio.json`에 적는다.
- 모임 시트 기능은 꺼 둔다(`config/settings.yaml`의 `sheet.enabled: false`). 주인이 말하기 전에는 켜지 않는다.
- `site/data/research/`의 지난 회차와 `site/data/history/`, `day_log.json`의 지난 기록은 고치지 않는다.
- 화면의 글은 짧은 존댓말로 쓰고 전문용어는 풀어 쓴다.

구조와 지난 결정은 `docs/HANDOFF.md`, AI 조사의 흐름은 `docs/RESEARCH.md`에 있다.
