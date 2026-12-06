"""Compare archived-media browser receipts without changing a checkout or spending."""
import json
from pathlib import Path
import sys

before, after, out = map(lambda value: Path(value).resolve(), sys.argv[1:])
old, new = [json.loads((item / 'whole-usage-receipt.json').read_text()) for item in (before, after)]
assert old['pins']['head'] != new['pins']['head']
assert not old['native_acceptance_met'] and new['native_acceptance_met']
assert old['actual_total_rows'] == 4 and new['actual_total_rows'] == 2
assert old['accounting_checked_usd'] == '2.772' and new['accounting_checked_usd'] == '1.386'
fixed = ('provider_generation_posts', 'archive_still_input_sha256', 'native_still_delivery_source_sha256',
         'archive_motion_and_native_delivery_sha256', 'actual_external_spend_usd')
assert all(old[key] == new[key] for key in fixed)
assert old['actual_external_spend_usd'] == 0
pairs = [{'pin': receipt['pins'], 'usage_rows': receipt['actual_total_rows'],
          'usage_total_usd': receipt['accounting_checked_usd'], 'visible_rows': receipt['ui']['rows']}
         for receipt in (old, new)]
out.write_text(json.dumps({'baseline': pairs[0], 'candidate': pairs[1], 'matched_evidence': {key: new[key] for key in fixed}}, ensure_ascii=False, indent=2)+'\n')
