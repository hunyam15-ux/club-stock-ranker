import time, requests
U = "https://data.sec.gov/submissions/CIK0000320193.json"
for ua in ("club-stock-ranker/1.0 (github.com/hunyam15-ux/club-stock-ranker)", "club-stock-ranker/1.0", "club-stock-ranker hunyam15-ux", "club-stock-ranker (+https://hunyam15-ux.github.io/club-stock-ranker/)", "club-stock-ranker (https://github.com/hunyam15-ux/club-stock-ranker)", "club-stock-ranker hunyam15-ux@users.noreply.github.com"):
    r = requests.get(U, headers={"User-Agent": ua}, timeout=30); print("UA", r.status_code, ua, "" if r.status_code == 200 else " ".join(r.text.split())[600:1000]); time.sleep(0.5)
