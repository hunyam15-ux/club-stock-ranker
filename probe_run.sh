set -eo pipefail
python3 probe_tmp.py hold
python3 -m collector.backtest --fin-budget 0
python3 probe_tmp.py show
git config user.name 'github-actions[bot]'; git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git add data/holdco.json site/data/backtest.json; git commit -qm 'data: 지주사 목록 · 국내 백테스트(지주사 제외)'; git stash -q -u; git pull --rebase -q origin main; git push -q
