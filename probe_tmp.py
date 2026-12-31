"""기본형: 200일 평균 아래의 싸고 튼튼한 종목을 어떻게 다룰지(감점·예외·제외) 비교(임시)"""
import sys, logging, yaml
from pathlib import Path
logging.basicConfig(level=logging.INFO, format='%(message)s')
cfg = yaml.safe_load(open('config/scoring.yaml', encoding='utf-8')); st = yaml.safe_load(open('config/settings.yaml', encoding='utf-8'))
S = 'strategy.selection.'; us = sys.argv[1] == 'us'
VX, P, CY, V, T_, K, HB = S + 'value_exempt', S + 'trend_penalty', S + 'cycle_exit', S + 'min_value', S + 'focus.temperature', 'strategy.core_satellite.core_size', 'strategy.hold_bonus'
new = [('now', '예외(감점 없음)', {})] + [(f'ex{p}', f'예외 + {p}점 감점', {P: p}) for p in (3, 5, 8, 10, 15)] + [('cy', '꺾이면 무조건 제외', {VX: None})] + [
    (f'no{p}', f'제외하지 않고 {p}점 감점', {CY: False, P: p}) for p in (0, 3, 5, 10)] + [
    (f'ex{p}t{t}', f'예외 + {p}점 감점 + 온도 {t}', {P: p, T_: t}) for p in (3, 5) for t in (4, 7, 10)] + [('cyt7', '무조건 제외 + 온도 7', {VX: None, T_: 7})] + [
    (f'ex5k{k}', f'예외 + 5점 감점 + {k}종목', {P: 5, K: k}) for k in (6, 10)] + [('ex5h0', '예외 + 5점 감점 + 보유 가산 없음', {P: 5, HB: 0})]
if not us: new += [(f'ex5g{v}', f'예외 + 5점 감점 + 가치 {v}점 미만 제외', {P: 5, V: v}) for v in (30, 35, 45, 50)] + [('cyg35', '무조건 제외 + 35점', {VX: None, V: 35}), ('cyg45', '무조건 제외 + 45점', {VX: None, V: 45})]
cfg['backtest']['variants'] = [{'id': a, 'name': b, 'desc': '', 'set': c} for a, b, c in new]
if not us:
    from collector import backtest
    r = backtest.run(cfg, st, Path('/tmp/kr.json'), 0)
else:
    from collector import backtest_us as U
    U.SHARED = tuple(a for a, _, _ in new)
    r = U.run(cfg, Path('/tmp/us.json'))
print('W 기준', r['benchmark']['stats'], {a: c.get('cagr') for a, c in r['benchmark']['split'].items()})
for a, b, _ in new:
    v = r['variants'][a]; print(f"W {sys.argv[1]} {b:<34} 연 {v['stats']['cagr']:6.2f} 손실 {v['stats']['mdd']:7.2f} 샤프 {v['stats']['sharpe']:5.2f} | 앞 {v['split']['설계 기간'].get('cagr')} 뒤 {v['split']['검증 기간'].get('cagr')} | 회전 {v['turnover_ann']} | 끝 {[x['name'] for x in v.get('last') or []][:8]}")
