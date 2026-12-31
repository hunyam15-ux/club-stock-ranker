"""새 규칙의 백테스트 결과 파일 만들기 · 전체 수집 확인(임시, 배포하지 않음)"""
import base64, gzip, json, subprocess, sys, time
from pathlib import Path


def sh(*a):
    t = time.time(); r = subprocess.run([sys.executable, '-m', *a], capture_output=True, text=True); L = r.stderr.split('\n')
    print('종료', a, r.returncode, round(time.time() - t), '초')
    if r.returncode: print(r.stderr[-3000:]); sys.exit(1)
    return L


def give(p):
    b = base64.b64encode(gzip.compress(Path(p).read_bytes(), 9)).decode()
    for i in range(0, len(b), 3000): print('B64', p, i // 3000, b[i:i + 3000])


mode = sys.argv[1]
if mode == 'bt':
    for m, f in (('collector.backtest', 'backtest'), ('collector.backtest_us', 'backtest_us'), ('collector.backtest_lev', 'backtest_lev')):
        L = sh(m, *(['--fin-budget', '0'] if f == 'backtest' else [])); print('\n'.join(L[-30:])); give(f'site/data/{f}.json')
elif mode == 'hot':
    L = sh('collector.hot'); print('\n'.join(L[-25:])); give('site/data/backtest_hot.json'); give('data/hot_codes.json')
else:
    L = sh('collector.main')
    for x in [x for x in L if any(k in x for k in ('초고위험형', 'WARNING', 'ERROR', '해외', '유니버스', '대가 점검표'))][:60]: print('로그', x[:600])
    D = json.load(open('site/data/latest.json')); m = D['meta']; po = m['portfolio']; U = json.load(open('site/data/us.json'))
    from collections import Counter
    S = D['stocks']; big = [s for s in S if (s['mcap_eok'] or 0) >= 10000]
    print('1조↑', len(big), Counter(s['score']['grade'] for s in big), 'US', Counter(s['grade'] for s in U['stocks']), len(U['stocks']))
    print('배분', [(a['label'], a['pct']) for a in po['allocation']], po.get('concentration'), po.get('risk'))
    for s in big[:30]: print('KR', s['rank'], s['name'], s['score']['total'], s['score']['grade'], s['pick'], 'up', s['score']['upside_pct'] and round(s['score']['upside_pct'], 1), 'w', s['weight_pct'], '|', s['score']['reason'])
    for e in po['log'][:25]: print('KR로그', e['status'], e['name'], e['total'], e.get('weight_pct'), e['why'])
    for e in po['us']['log'][:25]: print('US로그', e['status'], e['name'], e['total'], e.get('weight_pct'), e['why'])
    bad = [s['name'] for s in S if s['weight_pct'] > 0 and s['score']['grade'] in ('red', 'white')] + [s['name'] for s in U['stocks'] if s['weight_pct'] > 0 and s['grade'] in ('red', 'white')]; print('모순', bad)
    for p in ('site/data/portfolio.json', 'site/data/us.json'): give(p)
    d = {**D, 'stocks': [s for s in S if s['weight_pct'] > 0 or (s['mcap_eok'] or 0) >= 10000]}; Path('/tmp/l.json').write_text(json.dumps(d, ensure_ascii=False)); give('/tmp/l.json')
    for s in [s for s in S if s['weight_pct'] > 0][:2]: give(f"site/data/stock/{s['code']}.json")
