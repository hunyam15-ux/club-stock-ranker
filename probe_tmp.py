"""전체 수집을 새 규칙으로 돌려 보고 결과만 출력(임시, 배포하지 않음)"""
import json, subprocess, sys, time
from pathlib import Path
t = time.time()
r = subprocess.run([sys.executable, '-m', 'collector.main'], capture_output=True, text=True)
print('종료', r.returncode, round(time.time() - t), '초')
L = r.stderr.split('\n')
for x in L[-6:] if r.returncode else [x for x in L if any(k in x for k in ('초고위험형', 'WARNING', 'ERROR', 'Traceback', '해외', '유니버스', '고수익형 신호', '대가 점검표'))][:60]: print('로그', x[:600])
if r.returncode: print(r.stderr[-3000:]); sys.exit(1)
D = json.load(open('site/data/latest.json')); m = D['meta']; po = m['portfolio']; U = json.load(open('site/data/us.json'))
S = D['stocks']; print('등급', m['grade_counts'], len(S)); big = [s for s in S if (s['mcap_eok'] or 0) >= 10000]
from collections import Counter
print('1조↑', len(big), Counter(s['score']['grade'] for s in big))
for s in big[:45]: print('KR', s['rank'], s['name'], s['score']['total'], s['score']['grade'], s['pick'], 'up', s['score']['upside_pct'] and round(s['score']['upside_pct']), s['target_source'], 'w', s['weight_pct'], '|', s['score']['reason'])
for n in ('IPARK현대산업개발', '삼성전자', 'SK하이닉스', '삼성E&A', 'RFHIC', 'HMM', '이수스페셜티케미컬', '현대차', 'KB금융'):
    for s in S:
        if s['name'] == n: print('찾기', s['rank'], s['name'], s['score']['total'], s['score']['grade'], s['pick'], 'up', s['score']['upside_pct'], s['price'], s['target'], s['target_source'], s['weight_pct'], '|', s['score']['reason'])
print('배분', [(a['label'], a['pct']) for a in po['allocation']])
for e in po['log']: print('KR로그', e['status'], e['name'], e['total'], e.get('weight_pct'), e['why'])
for e in po['us']['log'][:26]: print('US로그', e['status'], e['name'], e['total'], e.get('weight_pct'), e['why'])
for s in U['stocks'][:22]: print('US', s['code'], s['name'], s['pick'], s['grade'], s['upside_pct'] and round(s['upside_pct']), s['weight_pct'], s['why'])
print('US등급', Counter(s['grade'] for s in U['stocks']), len(U['stocks']))
h = m['hot']
if h:
    print('HOT', {k: v for k, v in h.items() if k != 'rows'})
    for x in h['rows']: print('HOT행', json.dumps(x, ensure_ascii=False))
print('크기', {p.name: p.stat().st_size for p in Path('site/data').glob('*.json')})
