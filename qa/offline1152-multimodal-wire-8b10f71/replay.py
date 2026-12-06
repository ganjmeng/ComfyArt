"""Run the exact existing adapter test with optional in-memory media-role inversion."""
import argparse
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import wave

import av
import numpy as np
from PIL import Image
import pytest

parser = argparse.ArgumentParser()
parser.add_argument('case', choices=('baseline-swap', 'candidate-correct', 'candidate-swap'))
args = parser.parse_args()
OUT = Path(__file__).resolve().parent
MODEL = 'wavespeed-ai/minimax-h3/reference-to-video'
FIELDS = ('reference_images', 'reference_videos', 'reference_audios')
ROLES = dict(zip(FIELDS, ('image', 'video', 'audio')))


def local_only(method):
    def connect(sock, address):
        if isinstance(address, tuple):
            assert ipaddress.ip_address(address[0]).is_loopback, f'blocked non-loopback destination: {address[0]}'
        return method(sock, address)
    return connect


socket.socket.connect = local_only(socket.socket.connect)
socket.socket.connect_ex = local_only(socket.socket.connect_ex)


def valid_assets():
    image = io.BytesIO()
    Image.new('RGB', (32, 32), (12, 34, 56)).save(image, format='PNG')
    video = io.BytesIO()
    with av.open(video, mode='w', format='mp4') as clip:
        stream = clip.add_stream('mpeg4', rate=4)
        stream.width, stream.height, stream.pix_fmt = 32, 32, 'yuv420p'
        frames = np.zeros((32, 32, 3), dtype=np.uint8)
        frames[:, :, 1] = 190
        clip.mux(stream.encode(av.VideoFrame.from_ndarray(frames, format='rgb24')))
        clip.mux(stream.encode())
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as recording:
        recording.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        recording.writeframes((b'\x00\x10' * 10 + b'\x00\xf0' * 10) * 100)
    return {'image': image.getvalue(), 'video': video.getvalue(), 'audio': audio.getvalue()}


def info(data):
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


class RoleProof:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        from ComfyArt.api import wavespeed

        patch = item.funcargs['monkeypatch']
        ws = item.funcargs['ws']
        assets = valid_assets()
        if args.case == 'baseline-swap':
            write_file = item.module._input_file
            patch.setattr(item.module, '_input_png', lambda: write_file('src.png', assets['image']))
            patch.setattr(item.module, '_input_file', lambda filename: write_file(
                filename, assets['video' if filename == 'm.mp4' else 'audio']))
        if args.case.endswith('-swap'):
            production_media = wavespeed._media_fields

            async def swap(session, props, inputs, payload):
                if all(field in inputs for field in FIELDS):
                    inputs = dict(inputs, reference_videos=inputs['reference_audios'],
                                  reference_audios=inputs['reference_videos'])
                await production_media(session, props, inputs, payload)

            patch.setattr(wavespeed, '_media_fields', swap)
        outcome = yield
        failure = outcome.excinfo is not None
        if args.case == 'candidate-swap':
            assert failure and 'reference_videos must use the selected video clip' in str(outcome.excinfo[1])
        else:
            assert not failure
        attempts = ws['submit_attempts']
        assert len(attempts) == 3 and ws['submits'] == attempts and ws['uploads'] == 3
        model, body = attempts[0]
        assert model == MODEL and all(len(body[field]) == 1 for field in FIELDS)
        selected = {field: ws['upload_bodies'][body[field][0]] for field in FIELDS}
        expected = dict(ROLES)
        if args.case.endswith('-swap'):
            expected['reference_videos'], expected['reference_audios'] = 'audio', 'video'
        assert {field: assets[role] for field, role in expected.items()} == selected
        for role, filename in {'image': 'synthetic.png', 'video': 'synthetic.mp4', 'audio': 'synthetic.wav'}.items():
            (OUT / filename).write_bytes(assets[role])
        result = {
            'revision': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
            'case': args.case,
            'test_outcome': 'failed at selected reference video bytes' if failure else 'passed',
            'network': 'loopback only',
            'model_posts': [{'path': f'/api/v3/{name}', 'body': body} for name, body in attempts],
            'multipart_uploads': ws['uploads'],
            'uploads_by_url': {url: info(data) for url, data in ws['upload_bodies'].items()},
            'actual_media_by_field': expected,
            'synthetic_files': {role: info(data) for role, data in assets.items()},
        }
        (OUT / f'{args.case}.json').write_text(json.dumps(result, indent=2) + '\n')
        print(args.case, '3 provider POSTs, 3 uploads', expected)


os.environ.setdefault('COMFYART_SKIP_NODE_TESTS', '1')
raise SystemExit(pytest.main(['-q', '-s', 'tests/test_wavespeed.py::test_reference_motion_lipsync'], plugins=[RoleProof()]))
