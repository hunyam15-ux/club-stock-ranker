set -eo pipefail
python3 probe_tmp.py us
python3 -m collector.backtest --fin-budget 0
python3 probe_tmp.py kr
git config user.name 'github-actions[bot]'; git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git add data/fin_us data/us_est.json site/data/backtest.json site/data/backtest_us.json; git commit -qm 'data: SEC 재무 다시 정리 · 가치주 자리 백테스트'; git stash -q -u; git pull --rebase -q origin main; git push -q
