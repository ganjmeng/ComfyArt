"""Record preserved native supplier and quote lineage from an already-run replay."""
import json
from pathlib import Path
import sqlite3
import sys

out = Path(sys.argv[1]).resolve()
db, = {path.resolve() for path in out.glob('pytest/test_whole_usage_history*/user/__comfyart/data.db')}
with sqlite3.connect(f'{db.as_uri()}?mode=ro', uri=True) as connection:
    connection.row_factory = sqlite3.Row
    columns = {row['name'] for row in connection.execute('pragma table_info(agent_usage_events)')}
    fields = ['kind','reason','tool','amount_usd','status','call_id','run_id','artifact_ids']
    fields.extend(sorted(column for column in columns if any(key in column for key in ('bill','link','parent'))))
    rows = [dict(row) for row in connection.execute(f"select {', '.join(fields)} from agent_usage_events order by seq")]
    runs = [dict(row) for row in connection.execute('select id, status, status_detail from agent_runs order by created_at')]
    assert len(runs) == 1 and runs[0]['status'] == 'done'
    assert {row['call_id']:row['amount_usd'] for row in rows if row['call_id'].startswith('ws:')} == {
        'ws:offline-still-1':.09, 'ws:offline-motion-1':1.296
    }
    assert all(row['run_id'] == runs[0]['id'] for row in rows if row['call_id'].startswith('quote:') or row['kind'] == 'llm_tokens')
    table = connection.execute("select name from sqlite_master where type='table' and name='agent_usage_links'").fetchone()
    pairs = []
    if table:
        pairs = [dict(row) for row in connection.execute("""
            select a.seq as admission_event_id, p.seq as provider_event_id, a.tool as admission_tool,
                   a.call_id as admission_call, p.tool as provider_tool, p.call_id as provider_call,
                   a.amount_usd as admission_amount_usd, p.amount_usd as provider_amount_usd
            from agent_usage_links join agent_usage_events a on a.seq = admission_event_id
            join agent_usage_events p on p.seq = provider_event_id order by a.seq
        """)]
        assert [(p['admission_tool'],p['provider_call']) for p in pairs] == [
            ('generate_image','ws:offline-still-1'), ('animate_image','ws:offline-motion-1')
        ]
        assert all(p['admission_amount_usd'] == p['provider_amount_usd'] for p in pairs)
(out / 'observed-ledger.json').write_text(json.dumps({'native_run': runs[0], 'paid_events': [row for row in rows if row['kind']=='paid_call'],
                                                     'authoritative_links': pairs}, ensure_ascii=False, indent=2) + '\n')
