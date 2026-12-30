set -eo pipefail
python3 probe_tmp.py
git config user.name 'github-actions[bot]'; git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git add data/fin_us data/us_est.json; git commit -qm 'data: 미국 재무(SEC) · 추정치(야후) 첫 수집'; git stash -q -u; git pull --rebase -q origin main; git push -q
