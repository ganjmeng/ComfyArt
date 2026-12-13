import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

root = Path(__file__).resolve().parent
pins = {
    'before': ['9db927553255a86a232e4efd698da977db7cac9e','6c5662f159610ab2b9987ed839bb383d95eea6c5','74d0b8fd4e5b19d719248280999ebab5097191b7'],
    'after': ['c5a469babbd7bc63c1463d68ade7e854fa94bea9','eeca80e0503a9d1223bc7dbf2ea7e601c5fccdcf','a624577ec5d5479d21c874515417ab46241da293'],
}
rows = []
sources = {}
for label, revision in pins.items():
    directory = root / label
    assert (directory/'pins.txt').read_text().splitlines() == revision + ['989e4d4875c418aad22fb4e0356f94e79e1ce5ec']
    assert (directory/'exit.txt').read_text().strip() == ('0' if label == 'after' else '1')
    assert len(list(directory.glob('*-wire.json'))) == 6
    for w,h in ((512,512), (1024,768)):
        for k in (2,4,8):
            tier = f'{k}k'
            receipt = json.loads((directory/f'{tier}-{w}x{h}-wire.json').read_text())
            assert receipt['revision'] == revision[0]
            assert receipt['source_pixels'] == [w,h]
            assert receipt['selected_dimensions'] == [k*1024, k*1024*h//w]
            assert receipt['selected_tier'] == tier
            assert sources.setdefault(w,receipt['source_sha256']) == receipt['source_sha256']
            ((model, payload),) = receipt['actual_mock_http_posts']
            assert model == 'wavespeed-ai/image-upscaler'
            assert urlsplit(payload['image']).hostname == '127.0.0.1'
            assert set(payload) == {'image', 'target_resolution'}
            expected = tier if label == 'after' else ('4k' if k*1024 == 4*w else '2k')
            assert payload['target_resolution'] == expected
            assert receipt['test_passed'] == (tier == expected)
            suffix = '' if w == h else '-landscape'
            shot = directory / f'upscale-{tier}{suffix}-zh-light.png'
            rows.append({**receipt, 'screenshot':str(shot.relative_to(root)), 'screenshot_sha256':hashlib.sha256(shot.read_bytes()).hexdigest()})
            print(label, w, h, tier, expected, receipt['test_passed'])
assert len(set(sources.values())) == 2
(root/'receipt.json').write_text(json.dumps({'revision_tree_dist':pins, 'network':'Loopback-only WaveSpeed mock HTTP. No live provider or output-size check.', 'results':rows},indent=2)+'\n')
