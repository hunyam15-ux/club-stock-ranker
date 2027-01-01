"""AI 리서치: 숫자로 거른 후보를 사용자가 쓰는 Claude(Claude Code)가 웹에서 조사하고, 반박을 거쳐 최종 종목을 고른다. API 는 쓰지 않는다.

순서와 역할 나누기(찬성·반대 → 독립 검토 → 의장 결정)는 Vibe-Trading(MIT, https://github.com/HKUDS/Vibe-Trading)의
investment_committee 를 참고했다. 코드와 지시문은 이 사이트의 자료에 맞게 새로 썼다.

  facts.py      사이트 데이터 → 종목별 '사실표'(이름이 붙은 숫자 줄)
  shortlist.py  여러 관점으로 숫자 선별(1,200여 종목 → 40개 안팎)
  prompts.py    단계별 지시문과 답 형식
  desk.py       작업 폴더: 할 일을 적어 주고, Claude 가 적은 답의 형식을 본다
  check.py      답에 적힌 근거 확인: 있는 페이지인가, 숫자가 자료·원문에 있는가
  run.py        전체 진행과 저장. python -m research.run
"""
