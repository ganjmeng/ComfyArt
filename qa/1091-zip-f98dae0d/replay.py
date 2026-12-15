"""Replay local, de-identified board actions in a NEW isolated operator session."""
import json
from pathlib import Path
import subprocess
import sys

client, session, recipe = map(Path, sys.argv[1:])


def call(name, args):
    raw = subprocess.check_output([sys.executable, str(client), str(session), name, json.dumps(args)])
    result = json.loads(raw)
    if result.get('error'):
        raise ValueError((name, result['result']))
    return result.get('result')


def replace(value):
    if isinstance(value, list):
        return [replace(v) for v in value]
    if isinstance(value, dict):
        return {k:replace(v) for k,v in value.items()}
    if isinstance(value,str) and value.startswith('$shape'):
        return ids[value]
    return value


photos = sorted(call('get_canvas', {})['shapes'],key=lambda s:s['name'])
assert [p['name'] for p in photos] == ['01-after.jpg','02-before.jpg']
assert all(p['type']=='image' and p['pixels']=='2048x2048' for p in photos)
ids = {'$shape'+str(i):p['id'] for i,p in enumerate(photos)}
for step in json.loads(recipe.read_text()):
    name = step['name']
    assert name in {'create_frame','add_shape','add_gradient_shape','add_text','place_image',
                    'update_shapes','delete_shapes','view_canvas','export_artboard'}
    output = call(name, replace(step['arguments']))
    if step.get('creates'):
        new = output['shapes'] if 'shapes' in output else [output['id']]
        assert len(new) == len(step['creates'])
        ids.update(zip(step['creates'],new))
call('finish',{})
