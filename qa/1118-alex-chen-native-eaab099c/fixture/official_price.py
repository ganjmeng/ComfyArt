"""Send at most one exact source-free price enquiry through the existing QuoteFence."""
from decimal import Decimal
import os
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

from ComfyArt.api import wavespeed
from quote_transport import BALANCE, ORIGIN, PRICE, QuoteFence


def install(monkeypatch, out, model, size, *, official):
    expected = {'size': size}
    if official:
        monkeypatch.setenv('WAVESPEED_BASE_URL', ORIGIN)
    underlying = aiohttp.ClientSession._request
    attempts, unexpected = [], []
    marker = Path(os.environ['LINKEDIN_OFFICIAL_MARKER'])

    async def loopback_or_scripted(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        local = address.scheme == 'http' and address.hostname == '127.0.0.1'
        virtual_script = address.scheme == 'https' and (
            (address.hostname == 'api.deepseek.com' and address.path in {'/models', '/chat/completions'})
            or (address.hostname == 'llm.wavespeed.ai' and address.path == '/v1/models' and method == 'GET')
        )
        if not local and not virtual_script:
            unexpected.append({'host': address.hostname, 'path': address.path, 'method': method})
            raise AssertionError('Non-local request outside the quote fence')
        kwargs['allow_redirects'] = False
        return await underlying(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, '_request', loopback_or_scripted)
    fence = QuoteFence(out, wavespeed._base(), official=official, model=model, ratio='4:3', refs=False)
    fence.expected = expected
    fence.install(monkeypatch)
    fenced = aiohttp.ClientSession._request

    async def request(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if method.upper() == 'POST' and (address.scheme, address.netloc, address.path) == (
            fence.origin.scheme, fence.origin.netloc, PRICE
        ):
            assert not address.query and not address.fragment and not attempts
            assert kwargs.get('json') == {'model_id': model, 'input': expected}
            if official:
                # Consume the marker before the first request. Recovery requires reviewing this original attempt.
                marker.touch(mode=0o600, exist_ok=False)
            attempts.append({'model_id': model, 'input': expected})
        return await fenced(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, '_request', request)
    return fence, attempts, unexpected


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as response:
            assert response.status == 200
            payload = await response.json()
            value = Decimal(str(payload['data']['balance']))
            assert value.is_finite() and value >= 0
            return value
