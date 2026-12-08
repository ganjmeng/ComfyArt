"""One exact price request and no upstream media, using the shared QuoteFence."""

from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

from ComfyArt.api import wavespeed
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, QuoteFence


def reserve_once(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        json.dump(data, handle, ensure_ascii=False)
        handle.write('\n')
        handle.flush()
        os.fsync(handle.fileno())
    folder = os.open(Path(path).parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def verify_rehearsal(path, digest, pins, source_rows, brief, prompt_sha, model, expected):
    raw = Path(path).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    dry = json.loads(raw)
    assert dry['supplier_mode'] == 'loopback' and dry['passed'] is True
    assert (dry['pins'], dry['brief'], dry['planned_prompt_sha256']) == (pins, brief, prompt_sha)
    assert [(r['role'], r['sha256'], r['pixels']) for r in dry['ordered_native_refs']] == source_rows
    assert dry['quote_attempts'] == [{'model_id': model, 'input': expected}]
    assert dry['cancel'] == {'status': 202, 'selected': ['cancel']} and dry['mock_wallet_delta_usd'] == 0
    assert dry['answer'] == {'garment_change': {'selected': ['A']}}
    assert dry['tool_sequence'] == ['skill', 'ask_user', 'quote_plan'] and not dry['media_attempts']
    assert dry['native_terminal']['run']['stop']['code'] == 'user_stop:quote_declined'


def install_quote_gate(monkeypatch, out, *, official, marker, model, expected, standing):
    assert __debug__ and not marker.exists()
    if official:
        monkeypatch.setenv('WAVESPEED_BASE_URL', ORIGIN)
    supplier = urlsplit(wavespeed._base())
    base_request = aiohttp.ClientSession._request
    attempts, blocked, seen_schema = [], [], []

    def reject(method, path):
        blocked.append((method, path))
        raise ValueError('Quote-only transport blocked an unexpected operation')

    async def local_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.hostname not in {'127.0.0.1', 'api.deepseek.com', 'llm.wavespeed.ai'}:
            reject(method, address.path)
        if address.hostname != '127.0.0.1' and not (
            (address.hostname == 'api.deepseek.com' and address.path in {'/chat/completions', '/models'})
            or (address.hostname == 'llm.wavespeed.ai' and method.upper() == 'GET' and address.path == '/v1/models')
        ):
            reject(method, address.path)
        kwargs['allow_redirects'] = False
        return await base_request(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, '_request', local_only)
    fence = QuoteFence(out, wavespeed._base(), official=official, model=model, ratio='3:4', refs=False)
    fence.expected = expected
    fence.install(monkeypatch)
    fenced = aiohttp.ClientSession._request

    async def boundary(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        supplier_request = (address.scheme, address.netloc) == (supplier.scheme, supplier.netloc)
        path, verb = address.path, method.upper()
        if supplier_request:
            if address.query or address.fragment or address.username or address.password:
                reject(verb, path)
            if (verb, path) == ('POST', PRICE):
                if attempts or kwargs.get('data') is not None or kwargs.get('json') != {
                    'model_id': model, 'input': expected,
                }:
                    reject(verb, path)
                reserve_once(marker, {'operation': 'price-only', **standing})
                attempts.append(kwargs['json'])
            elif (verb, path) not in {('GET', MODELS), ('GET', BALANCE)}:
                reject(verb, path)
        elif path.startswith('/api/v3/'):
            reject(verb, path)
        response = await fenced(session, method, url, *args, **kwargs)
        if supplier_request and (verb, path) == ('GET', MODELS) and response.status == 200 and not seen_schema:
            data = (await response.json(content_type=None))['data']
            [row] = [item for item in data if item.get('model_id') == model]
            schema = wavespeed._schema(row)
            props = schema['properties']
            assert expected['aspect_ratio'] in props['aspect_ratio']['enum']
            assert expected['resolution'] in props['resolution']['enum']
            assert props['images'].get('maxItems', 2) >= len(expected['images'])
            seen_schema.append({'model': model, 'official': official, 'schema': schema})
            (out / 'selected-catalog-schema.json').write_text(json.dumps(seen_schema[0], ensure_ascii=False, indent=2) + '\n')
        return response

    monkeypatch.setattr(aiohttp.ClientSession, '_request', boundary)
    return fence, attempts, blocked, seen_schema


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(f'{wavespeed._base().rstrip("/")}{BALANCE}') as response:
            response.raise_for_status()
            return Decimal(str((await response.json())['data']['balance']))
