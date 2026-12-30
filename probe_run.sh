set -eo pipefail
python3 -m collector.backtest_lev 2>&1 | grep -E '섞은|Error|Traceback' | sed 's/^/P /'
git config user.name 'github-actions[bot]'; git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git add site/data/backtest_lev.json; git commit -qm 'data: 고수익형 비교 다시 계산'; git stash -q -u; git pull --rebase -q origin main; git push -q
