set -eo pipefail
python3 probe_tmp.py
git config user.name 'github-actions[bot]'; git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git add data/fin_us site/data/backtest_us.json; git commit -qm 'data: 미국 백테스트(계산식 민감도 포함)'; git stash -q -u; git pull --rebase -q origin main; git push -q
