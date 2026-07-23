#!/usr/bin/env python3
"""Focused bug verification for Pocket Option bridge 422/slice crash fix."""
import json
import time
from pathlib import Path

import requests

APP = Path('/app')
ENV = APP / 'frontend' / '.env'
BASE_URL = None
for line in ENV.read_text().splitlines():
    if line.startswith('REACT_APP_BACKEND_URL='):
        BASE_URL = line.split('=', 1)[1].strip().rstrip('/')
        break
if not BASE_URL:
    raise RuntimeError('REACT_APP_BACKEND_URL not found')

SESSION = f"bug-bridge-{int(time.time())}"
TIMEOUT = 20


def req(method, path, **kwargs):
    url = BASE_URL + path
    kwargs.setdefault('timeout', TIMEOUT)
    return requests.request(method, url, **kwargs)


def state_total_signals():
    r = req('GET', '/api/state')
    r.raise_for_status()
    body = r.json()
    return body['bridge'].get('total_signals', 0), body


def assert_true(cond, msg):
    if not cond:
        raise AssertionError(msg)


def generate_signal_ticks(count=42):
    # Minute-spanning, smooth upward prices. Future timestamps avoid being rejected as
    # out-of-order if previous tests/simulator already created current EURUSD state.
    now = int(time.time() * 1000)
    aligned = now - (now % 60000) + 60000
    ticks = []
    price = 1.0800
    for i in range(count):
        price += 0.0005 + (0.00002 if i % 2 == 0 else -0.00001)
        ticks.append({'asset': 'EURUSD_otc', 'ts': aligned + i * 60000, 'price': round(price, 6)})
    return ticks


def main():
    results = {
        'base_url': BASE_URL,
        'checks': {},
    }

    # Ensure simulator is not racing the bridge counters before narrow tests.
    stop = req('POST', '/api/simulator/stop')
    results['checks']['simulator_stop'] = {'status': stop.status_code, 'body': stop.text[:300]}
    assert_true(stop.status_code == 200, f'simulator stop failed: {stop.status_code} {stop.text}')
    time.sleep(0.5)

    # 1) Mixed malformed batch must not 422; good ticks accepted, bad ticks dropped.
    now_ms = int(time.time() * 1000)
    mixed_payload = {
        'session': SESSION,
        'ws_url': 'wss://mock-pocketoption.invalid/socket',
        'current_asset': 'EURUSD_otc',
        'ticks': [
            {'asset': 'EURUSD_otc', 'ts': now_ms, 'price': 1.0875},
            {'asset': None, 'ts': 0, 'price': None},
            {'asset': '', 'price': 'NaN', 'ts': 'bad'},
            {'asset': 'GBPUSD_otc', 'ts': now_ms, 'price': 1.2634},
        ],
    }
    mixed = req('POST', '/api/bridge/frames', json=mixed_payload)
    results['checks']['mixed_batch'] = {'status': mixed.status_code, 'body': mixed.text[:500]}
    assert_true(mixed.status_code == 200, f'mixed batch returned non-200: {mixed.status_code} {mixed.text}')
    mixed_json = mixed.json()
    assert_true(mixed_json.get('ok') is True, f'mixed batch ok not true: {mixed_json}')
    assert_true(mixed_json.get('accepted') == 2, f'mixed accepted expected 2 got {mixed_json}')
    assert_true(mixed_json.get('rejected') == 2, f'mixed rejected expected 2 got {mixed_json}')

    # Additional edge cases from the report: completely missing fields, numeric NaN, null/string prices.
    edge_payload = {
        'session': SESSION,
        'ws_url': 'wss://mock-pocketoption.invalid/socket',
        'current_asset': 'EURUSD_otc',
        'ticks': [
            {'asset': 'EURUSD_otc', 'ts': now_ms + 1000, 'price': 1.0876},
            {},
            {'asset': 'EURUSD_otc'},
            {'asset': 'EURUSD_otc', 'ts': 'bad', 'price': float('nan')},
            {'asset': 'EURUSD_otc', 'ts': now_ms + 1000, 'price': '1.0877'},
            {'asset': 'USDJPY_otc', 'price': 150.12},
        ],
    }
    edge = req(
        'POST',
        '/api/bridge/frames',
        data=json.dumps(edge_payload, allow_nan=True),
        headers={'Content-Type': 'application/json'},
    )
    results['checks']['extra_malformed_edges'] = {'status': edge.status_code, 'body': edge.text[:500]}
    assert_true(edge.status_code == 200, f'edge malformed batch returned non-200: {edge.status_code} {edge.text}')
    edge_json = edge.json()
    assert_true(edge_json.get('accepted') == 2, f'edge accepted expected 2 got {edge_json}')
    assert_true(edge_json.get('rejected') == 4, f'edge rejected expected 4 got {edge_json}')

    # 2) Userscript markers and old problematic line absence.
    us = req('GET', '/api/bridge/userscript.user.js')
    results['checks']['userscript_fetch'] = {'status': us.status_code, 'length': len(us.text)}
    assert_true(us.status_code == 200, f'userscript GET failed: {us.status_code}')
    text = us.text
    required_markers = ['sanitizeTicks', 'bruteExtract', 'setError', 'try {', 'catch', 'v1.3']
    missing = [m for m in required_markers if m not in text]
    assert_true(not missing, f'userscript missing markers: {missing}')
    assert_true('debugSample(url, text.slice(0, 400))' not in text, 'old unsafe debugSample(url, text.slice(0, 400)) line still present')
    assert_true('safeStr' in text and 'debugSample(url, text)' in text, 'safeStr/debugSample defensive refactor not evident')
    results['checks']['userscript_markers'] = {'required_markers': required_markers, 'old_line_absent': True}

    # 3) Valid candle-spanning ticks still drive signal generation.
    before_signals, _ = state_total_signals()
    ticks = generate_signal_ticks(42)
    signal_payload = {
        'session': SESSION,
        'ws_url': 'wss://mock-pocketoption.invalid/socket',
        'current_asset': 'EURUSD_otc',
        'ticks': ticks,
    }
    valid = req('POST', '/api/bridge/frames', json=signal_payload)
    results['checks']['valid_42_ticks'] = {'status': valid.status_code, 'body': valid.text[:500]}
    assert_true(valid.status_code == 200, f'valid ticks returned non-200: {valid.status_code} {valid.text}')
    valid_json = valid.json()
    assert_true(valid_json.get('accepted') == len(ticks), f'valid accepted mismatch: {valid_json}')
    assert_true(valid_json.get('rejected') == 0, f'valid rejected expected 0: {valid_json}')
    time.sleep(1.0)
    after_signals, after_state = state_total_signals()
    results['checks']['signals_increment'] = {
        'before_total_signals': before_signals,
        'after_total_signals': after_signals,
        'delta': after_signals - before_signals,
        'assets_tracked': after_state.get('assets_tracked'),
    }
    assert_true(after_signals > before_signals, f'total_signals did not increment: before={before_signals}, after={after_signals}')

    # 4) Simulator start regression check.
    sim = req('POST', '/api/simulator/start', params={'count': 2})
    results['checks']['simulator_start'] = {'status': sim.status_code, 'body': sim.text[:500]}
    assert_true(sim.status_code == 200, f'simulator start failed: {sim.status_code} {sim.text}')
    sim_json = sim.json()
    assert_true(sim_json.get('ok') is True and len(sim_json.get('assets', [])) == 2, f'simulator start body bad: {sim_json}')
    time.sleep(0.5)
    sim_state = req('GET', '/api/state')
    results['checks']['state_after_simulator_start'] = {'status': sim_state.status_code, 'body': sim_state.text[:500]}
    assert_true(sim_state.status_code == 200, f'state after simulator failed: {sim_state.status_code}')
    assert_true(sim_state.json()['bridge'].get('mode') == 'SIMULATED', f"simulator mode not SIMULATED: {sim_state.json()['bridge']}")

    # Leave environment quiet for next tester.
    final_stop = req('POST', '/api/simulator/stop')
    results['checks']['final_simulator_stop'] = {'status': final_stop.status_code, 'body': final_stop.text[:300]}

    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()