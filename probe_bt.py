"""기본형: 비싼 종목을 거르면 성적이 어떻게 되나(임시)"""
import sys, logging, yaml
from pathlib import Path
logging.basicConfig(level=logging.INFO, format='%(message)s')
cfg = yaml.safe_load(open('config/scoring.yaml', encoding='utf-8')); st = yaml.safe_load(open('config/settings.yaml', encoding='utf-8'))
W = 'strategy.selection.weights'; V = 'strategy.selection.min_value'; VS = 'strategy.selection.value_slots'
w = lambda q, v, g, t, l: {'quality': q, 'value': v, 'growth': g, 'trend': t, 'low_vol': l}
VX = 'strategy.selection.value_exempt'; T_ = 'strategy.selection.focus.temperature'; CY = 'strategy.selection.cycle_exit'; HB = 'strategy.hold_bonus'
x = lambda v=70, q=50, turn=False: {'min_value': v, 'min_quality': q, **({'turn': True} if turn else {})}
new = [('now', '지금 방식', {})] + [(f'g{v}', f'가치주 자리 + {v}점 미만 제외', {V: v}) for v in (35, 40, 45)] + [(f'nvg{v}', f'가치주 자리 없이 + {v}점 미만 제외', {VS: None, V: v}) for v in (25, 35, 40, 45)] + [
    ('ex', '싸고 튼튼하면 200일선 예외', {VS: None, VX: x()})] + [(f'exg{v}', f'예외 + {v}점 미만 제외', {VS: None, VX: x(), V: v}) for v in (20, 30, 35, 40, 45)] + [
    ('ex60', '예외(가치 60) + 40점 미만 제외', {VS: None, VX: x(60, 50), V: 40}), ('exq60', '예외(퀄리티 60) + 40점 미만 제외', {VS: None, VX: x(70, 60), V: 40}), ('ext', '예외(60일선 회복) + 40점 미만 제외', {VS: None, VX: x(70, 50, True), V: 40}),
    ('ext10', '예외 + 40점 미만 제외 + 온도 10', {VS: None, VX: x(), V: 40, T_: 10}), ('nc', '200일선 안 봄 + 40점 미만 제외', {VS: None, V: 40, CY: False}), ('hb0', '예외 + 40점 미만 제외 + 보유 가산 없음', {VS: None, VX: x(), V: 40, HB: 0}),
    ('k6', '예외 + 40점 미만 제외 + 6종목', {VS: None, VX: x(), V: 40, 'strategy.core_satellite.core_size': 6}), ('k10', '예외 + 40점 미만 제외 + 10종목', {VS: None, VX: x(), V: 40, 'strategy.core_satellite.core_size': 10})]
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
