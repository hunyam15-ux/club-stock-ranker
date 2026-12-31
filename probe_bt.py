"""기본형: 비싼 종목을 거르면 성적이 어떻게 되나(임시)"""
import sys, logging, yaml
from pathlib import Path
logging.basicConfig(level=logging.INFO, format='%(message)s')
cfg = yaml.safe_load(open('config/scoring.yaml', encoding='utf-8')); st = yaml.safe_load(open('config/settings.yaml', encoding='utf-8'))
W = 'strategy.selection.weights'; V = 'strategy.selection.min_value'; VS = 'strategy.selection.value_slots'
w = lambda q, v, g, t, l: {'quality': q, 'value': v, 'growth': g, 'trend': t, 'low_vol': l}
new = [('now', '지금 방식', {})] + [(f'g{x}', f'가치 {x}점 미만 제외', {V: x}) for x in (20, 30, 40, 50)] + [
    ('w25', '가격 비중 25(성장35·추세20)', {W: w(15, 25, 35, 20, 5)}), ('w25g30', '가격 비중 25 + 30점 미만 제외', {W: w(15, 25, 35, 20, 5), V: 30}), ('w25g40', '가격 비중 25 + 40점 미만 제외', {W: w(15, 25, 35, 20, 5), V: 40}),
    ('w30', '가격 30·성장 20·추세 20·퀄리티 20·안정 10', {W: w(20, 30, 20, 20, 10)}), ('w30g40', '위 + 40점 미만 제외', {W: w(20, 30, 20, 20, 10), V: 40}), ('nog', '성장 0·가격 30·퀄리티 30·추세 30', {W: w(30, 30, 0, 30, 10)}),
    ('t10', '비중 차이 완만(온도 10)', {'strategy.selection.focus.temperature': 10}), ('t10g30', '온도 10 + 30점 미만 제외', {'strategy.selection.focus.temperature': 10, V: 30}), ('t10g40', '온도 10 + 40점 미만 제외', {'strategy.selection.focus.temperature': 10, V: 40}),
    ('nv', '가치주 자리 없이', {VS: None}), ('nvg30', '가치주 자리 없이 + 30점 미만 제외', {VS: None, V: 30}), ('nvg40', '가치주 자리 없이 + 40점 미만 제외', {VS: None, V: 40})]
cfg['backtest']['variants'] = [{'id': a, 'name': b, 'desc': '', 'set': c} for a, b, c in new]
if sys.argv[1] == 'kr':
    from collector import backtest
    r = backtest.run(cfg, st, Path('/tmp/kr.json'), 0)
else:
    from collector import backtest_us as U
    U.VALUE_IDS = tuple(a for a, _, _ in new)
    r = U.run(cfg, Path('/tmp/us.json'))
print('기준', r['benchmark']['stats'], {a: c.get('cagr') for a, c in r['benchmark']['split'].items()})
for a, b, _ in new:
    v = r['variants'][a]; print(f"{sys.argv[1]} {b:<34} 연 {v['stats']['cagr']:6.2f} 손실 {v['stats']['mdd']:7.2f} 샤프 {v['stats']['sharpe']:5.2f} | 앞 {v['split']['설계 기간'].get('cagr')} 뒤 {v['split']['검증 기간'].get('cagr')} | 회전 {v['turnover_ann']} | 끝 {[x['name'] for x in v.get('last') or []][:8]}")
