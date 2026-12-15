"""Check completion against the saved native action trace in the app's test host."""
from pathlib import Path
import json
import sys

import conftest  # ComfyUI host
from ComfyArt.bot.self_check import check, ArtboardState

here = Path(__file__).resolve().parent
folder = Path(sys.argv[1])
def read(name):
    return json.loads((folder/name).read_text())

task = (here/'task.txt').read_text()
skill = (here/'read.txt').read_text()
assert skill and task.endswith(skill)
goal = task[:-len(skill)].strip()
blocks = []
for i,row in enumerate(read('trace.json')):
    result = read(f'reply-{i}.json')['result']
    blocks += [dict(type='tool_use', name=row['name'], input=row['arguments'], id=str(i)),
               dict(type='tool_result', name=row['name'], text=json.dumps(result), status='error' if row['error'] else 'success', id=str(i))]
assert row['name'] == 'export_artboard' and not row['error']
layers = {r['id']:(r['parentId'],r['type']) for r in read('layers.json')}
for case,prompt,events,revision in [
 ('current',goal,blocks,result['content_revision']),
 ('missing',goal,[b for b in blocks if b['name']!='export_artboard'],result['content_revision']),
 ('stale',goal,blocks,'other'),
 ('extra',goal+'再生成一张背景图。',blocks,result['content_revision'])]:
    state = {result['id']:ArtboardState((2048,1152),revision)}
    sc = check(prompt,events,canvas_export_revisions=state,live_layers=layers)
    print(case,sc.from_native_export,sc.passed,sc.missing)
    assert sc.passed == (case=='current')
