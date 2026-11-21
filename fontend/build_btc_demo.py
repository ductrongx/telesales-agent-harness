"""Prepare the public BTC scenario inputs for the offline UI preview."""
from datetime import date, timedelta
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
btc = root / 'dataset' / 'btc'
reference = date.fromisoformat(json.loads((btc / 'catalog/products.json').read_text(encoding='utf-8'))['reference_date'])
scenarios = []
for path in sorted((btc / 'test_set/public_sample').glob('SAMPLE-*.json')):
    data = json.loads(path.read_text(encoding='utf-8'))
    first = data['calls']['call_1']
    base = date.fromisoformat(first.get('call_date', reference.isoformat()))
    for key, call in data['calls'].items():
        day = date.fromisoformat(call['call_date']) if call.get('call_date') else base + timedelta(days=call.get('days_later', 0))
        scenarios.append({
            'scenario_id': data['scenario_id'], 'call': key,
            'customer_name': data.get('customer_name', ''),
            'channel': call.get('channel', 'hotline'), 'date': day.isoformat(),
            'turns': call.get('customer_turns', []),
        })
out = root / 'fontend/assets/btc-demo-data.js'
out.write_text('// Generated from dataset/btc/test_set/public_sample; do not edit.\nwindow.BtcPublicScenarios = ' + json.dumps(scenarios, ensure_ascii=False, indent=2) + ';\n', encoding='utf-8')
print(f'Prepared {len(scenarios)} calls from {len(list((btc / "test_set/public_sample").glob("SAMPLE-*.json")))} public scenarios.')
