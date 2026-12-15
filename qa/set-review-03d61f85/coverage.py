"""Check visible MCP previews against local sources, in addition to the export audit."""
import json
import sys
from pathlib import Path
from PIL import Image, ImageChops, ImageStat

assets, manifest, run = map(Path, sys.argv[1:])


def read(file):
    return json.loads(file.read_text())


def sample(im):
    return im.convert('RGB').resize((64, 64), Image.Resampling.LANCZOS)


def difference(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def region(im, rect):
    x, y, w, h = (rect[k] for k in ('x', 'y', 'width', 'height'))
    assert 0 <= x < x+w <= im.width and 0 <= y < y+h <= im.height
    return im.crop((x, y, x+w, y+h))


def audit(label, spec):
    session = run / label
    sources = {'target': spec}
    sources.update({f'reference-{i}': r for i, r in enumerate(spec['references'], 1)})
    roles = {Path(v['path']).name: k for k,v in sources.items()}
    assert len(roles) == len(sources)
    originals = {k: Image.open(assets/v['path']) for k,v in sources.items()}
    for key, im in originals.items():
        assert list(im.size) == sources[key]['pixels']
    thumbs = {k: sample(im) for k,im in originals.items()}
    mapping, evidence, seen = {}, [], set()
    trace = read(session/'trace.json')
    assert read(session/f'reply-{len(trace)}.json') == {'ended': True}
    for i, step in enumerate(trace):
        reply = read(session/f'reply-{i}.json')
        if reply['error']:
            continue
        data = reply['result']
        args = step['arguments']
        if step['name'] == 'get_canvas':
            for item in data['shapes']:
                if item.get('name') in roles:
                    mapping[item['id']] = roles[item['name']]
        if step['name'] != 'view_canvas' or not reply['images']:
            continue
        assert len(reply['images']) == 1
        preview = Image.open(session/reply['images'][0])
        ids = args.get('ids', [])
        if not data.get('tiles') and len(ids) != 1:
            continue
        tiles = data.get('tiles') or [dict(id=ids[0], x=0, y=0, width=preview.width,
                                           height=preview.height, crop=args.get('crop'))]
        assert [t['id'] for t in tiles] == ids
        assert [data['width'], data['height']] == list(preview.size)
        if 'tiles' not in data:
            assert data['id'] == ids[0] and data.get('crop') == args.get('crop')
        for j,tile in enumerate(tiles):
            role = mapping.get(tile['id'])
            if not role:
                continue  # New frames or placements are covered by the separate export check.
            info = tile if 'tiles' in data else data
            assert [info['source_width'], info['source_height']] == sources[role]['pixels']
            crop = args['tile_crops'][j] if 'tile_crops' in args else args.get('crop')
            assert tile.get('crop') == crop
            actual = sample(region(preview, tile))
            expected = sample(region(originals[role], crop)) if crop else thumbs[role]
            error = difference(actual, expected)
            assert error < 8, (label, i, role, error)
            row = dict(step=i, tile=j, role=role, crop=crop, mae=round(error,3))
            if not crop:
                other = min(difference(actual,v) for k,v in thumbs.items() if k != role)
                assert error < other
                row['closest_other_mae'] = round(other,3)
                seen.add(role)
            evidence.append(row)
    assert seen == set(sources), (label, set(sources)-seen)
    return evidence


print(json.dumps({k:audit(k,s) for k,s in read(manifest).items()},indent=2))
