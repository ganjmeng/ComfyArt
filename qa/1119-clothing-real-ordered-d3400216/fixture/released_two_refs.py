"""One release-bound native edit with two pinned PNG references."""
import asyncio
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from time import time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
from PIL import Image

from ComfyArt.api import chat_store
from quote_gate import reserve_once
from quote_transport import PRICE
from released_one_image import ReleasedOneImage


UPLOAD = '/api/v3/media/upload/binary'
SUFFIXES = ('', '.upload-1', '.upload-1-accepted', '.upload-2', '.upload-2-accepted', '.generation', '.accepted')


def checked_cancel(path, expected_digest, scenario, *, live):
    raw = Path(path).read_bytes()
    digest = sha256(raw).hexdigest()
    assert digest == expected_digest
    got = json.loads(raw)
    assert got['supplier_mode'] == ('official' if live else 'loopback') and got['official_price'] is live
    assert got['passed'] and got['wallet_delta_usd'] == '0' and got['pins'] == scenario['pins']
    assert got['brief'] == scenario['brief'] and got['planned_prompt_sha256'] == scenario['prompt_sha256']
    assert got['answer'] == {'garment_change': {'selected': ['A']}} and got['cancel'] == {'status': 202, 'selected': ['cancel']}
    assert got['native_terminal']['run']['stop']['code'] == 'user_stop:quote_declined'
    assert len(got['quote']['lines']) == 1 and got['quote']['price_state'] == 'quote'
    actual = [{k: row[k] for k in ('role', 'sha256', 'pixels')} for row in got['ordered_native_refs']]
    assert actual == [{k: row[k] for k in ('role', 'sha256', 'pixels')} for row in scenario['references']]
    assert not got['media_attempts'] and not got['supplier_fence_blocked'] and not got['supplier']['submits'] and not got['supplier']['uploads']
    [quote] = got['prices']
    assert quote['http'] == 200 and quote['model'] == scenario['model'] and quote['parameters'] == scenario['tier']
    assert got['quote_attempts'] == [{'model_id': scenario['model'], 'input': scenario['tier']}]
    assert Decimal(quote['amount_usd']) == Decimal(got['quote_total_usd']) == Decimal(scenario['maximum_usd'])
    return {'sha256': digest, 'amount_usd': quote['amount_usd'], 'native_total_label': got['quote']['total']}


async def read_png_form(form, expected):
    assert isinstance(form, aiohttp.FormData)
    payload = form()
    content_type = payload.headers['Content-Type']
    assert content_type.startswith('multipart/form-data;')
    raw = BytesIO()
    limit = 12 * 1024 * 1024

    class BoundedWriter:
        async def write(self, chunk):
            assert raw.tell() + len(chunk) <= limit + 8192
            raw.write(chunk)

    await payload.write(BoundedWriter())
    message = BytesParser(policy=policy.default).parsebytes(
        b'Content-Type: ' + content_type.encode('ascii') + b'\r\nMIME-Version: 1.0\r\n\r\n' + raw.getvalue())
    assert message.is_multipart() and not message.defects
    [file] = list(message.iter_parts())
    assert not file.defects and file.get_param('name', header='content-disposition') == 'file'
    assert file.get_filename() and file.get_content_type() == 'image/png' and not file.get('Content-Transfer-Encoding')
    data = file.get_payload(decode=True)
    assert data and len(data) <= limit and sha256(data).hexdigest() == expected['sha256']
    with Image.open(BytesIO(data)) as image:
        assert image.format == 'PNG' and list(image.size) == expected['pixels']
        image.verify()
    return data


class ReleasedTwoRefs(ReleasedOneImage):
    def __init__(self, monkeypatch, out, scenario, quote, mock, *, live, marker):
        assert __debug__ and not any(Path(str(marker) + suffix).exists() for suffix in SUFFIXES)
        assert len(scenario['references']) == 2 and Decimal(quote['amount_usd']) == Decimal(scenario['maximum_usd'])
        super().__init__(monkeypatch, out, scenario, quote, mock, live=live, marker=marker,
                         maximum=Decimal(scenario['maximum_usd']), proxy=os.environ.get('HTTPS_PROXY'))
        self.pricing = {'model_id': scenario['model'], 'input': scenario['tier']}
        self.upload_urls = []
        self.browser_job = self.price_attempted = self.upload_active = False

    async def await_release(self, card):
        [native] = [b for item in chat_store.list_messages(self.quote_chat) for b in item.get('blocks', [])
                    if b.get('kind') == 'plan_quote' and b.get('status') == 'pending']
        assert native == card and self.price_count == 1 and self.opening >= self.amount
        assert native['total'] == self.historical_quote['native_total_label'] and not self.marker.exists()
        expires = min(time() + 180, native['expires_at'])
        assert time() < expires
        ready = {'pins': self.scenario['pins'], 'scenario': self.scenario['scenario'], 'mode': 'live' if self.live else 'simulate',
                 'nonce': uuid4().hex, 'ask_id': native['ask_id'], 'model': self.scenario['model'], 'tier': self.scenario['tier'],
                 'source_refs': self.scenario['references'], 'output_count': 1, 'expires_at': expires,
                 'prompt_sha256': self.scenario['prompt_sha256'], 'supplier_usd': str(self.amount),
                 'official_quote_sha256': self.historical_quote['sha256']}
        reserve_once(self.out / 'review-ready.json', ready)
        if self.live:
            release = self.out / 'release.json'
            while not release.is_file():
                assert time() < expires, 'Live operator release expired'
                await asyncio.sleep(0.2)
            assert not release.is_symlink() and json.loads(release.read_bytes()) == ready
        self.release = ready
        self.check_release(native['ask_id'])
        self.record('released' if self.live else 'simulated_release', ask_id=native['ask_id'], source_count=2)

    def reservation(self, suffix, event, **fields):
        reserve_once(Path(str(self.marker) + suffix), {
            'event': event, 'ask_id': self.confirmation, 'pins': self.scenario['pins'], 'price_request': self.pricing,
            'references': self.scenario['references'], 'amount_usd': str(self.amount),
            'official_quote_sha256': self.historical_quote['sha256'], 'prompt_sha256': self.scenario['prompt_sha256'],
            **fields,
        })
        self.record(event, ask_id=self.confirmation, **fields)

    async def post(self, session, path, **payload):
        try:
            return await self.upstream(session, 'POST', self.destination + path, timeout=aiohttp.ClientTimeout(total=60),
                                       **self.request_options(), **payload)
        except (aiohttp.ClientError, TimeoutError):
            raise RuntimeError('Supplier outcome unknown after reservation; reconcile without retries') from None

    async def upload(self, session, form):
        index = len(self.upload_urls)
        assert index < 2 and self.confirmation and self.browser_job and not self.upload_active and self.price_count == 1
        self.upload_active = True
        self.check_release(self.confirmation)
        expected = self.scenario['references'][index]
        raw = await read_png_form(form, expected)
        if index == 0:
            assert not self.marker.exists() and await self.balance() == self.opening and self.opening >= self.amount
            self.check_release(self.confirmation)
            self.reservation('', 'release_reserved')
        self.check_release(self.confirmation)
        suffix = f'.upload-{index + 1}'
        self.reservation(suffix, 'upload_attempt', slot=index + 1, reference_sha256=expected['sha256'])
        canonical = aiohttp.FormData()
        canonical.add_field('file', raw, filename=expected['name'], content_type='image/png')
        response = await self.post(session, UPLOAD, data=canonical)
        try:
            assert response.status == 200
            info = await response.json(content_type=None)
            assert info.get('code') in {None, 200}
            uploaded = info['data']['download_url']
            uri = urlsplit(uploaded)
            assert uri.hostname and not (uri.username or uri.password or uri.fragment)
            assert (uri.scheme == 'https' and uri.port in {None, 443}) if self.live else (
                f'{uri.scheme}://{uri.netloc}' == self.destination and not uri.query)
            assert uploaded not in self.upload_urls
            self.reservation(suffix + '-accepted', 'upload_accepted', slot=index + 1, reference_sha256=expected['sha256'])
            self.upload_urls.append(uploaded)
            self.upload_active = False
            return response
        except Exception:
            response.close()
            raise RuntimeError('Upload outcome requires reservation review; no retry') from None

    async def generate(self, session, body):
        assert self.confirmation and self.browser_job and self.price_count == 1 and self.marker.exists()
        assert not self.upload_active and not self.task and len(self.upload_urls) == 2
        self.check_release(self.confirmation)
        assert set(body) == {'aspect_ratio', 'resolution', 'images', 'prompt'}
        assert body['aspect_ratio'] == self.scenario['tier']['aspect_ratio'] and body['resolution'] == self.scenario['tier']['resolution']
        assert body['images'] == self.upload_urls
        prompt = body['prompt']
        assert sha256(prompt.encode()).hexdigest() == self.scenario['prompt_sha256']
        assert not re.search(r'(?:https?://|data:image|\b[0-9a-f]{64}\b)', prompt, re.I)
        self.reservation('.generation', 'generation_attempt', source_count=2)
        response = await self.post(session, '/api/v3/' + self.scenario['model'], json=body)
        try:
            assert response.status == 200
            info = await response.json(content_type=None)
            assert info.get('code') in {None, 200}
            task = info['data']['id']
            assert re.fullmatch(r'[A-Za-z0-9_-]{1,128}', task)
            self.reservation('.accepted', 'generation_accepted', task=task, source_count=2)
            self.task = task
            return response
        except Exception:
            response.close()
            raise RuntimeError('Task acceptance requires reservation review; no retry') from None

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.hostname in {'api.deepseek.com', 'llm.wavespeed.ai'}:
            assert not (address.query or address.username or address.password or address.fragment)
            allowed = {('api.deepseek.com', 'GET', '/models'), ('api.deepseek.com', 'POST', '/chat/completions'),
                       ('llm.wavespeed.ai', 'GET', '/v1/models')}
            assert (address.hostname, method.upper(), address.path) in allowed
            kwargs['allow_redirects'] = False
            # The inherited scripted planner redirects these exact discovery/completion calls to its loopback server.
            return await self.forward(session, method, url, *args, **kwargs)
        if f'{address.scheme}://{address.netloc}' == self.destination:
            operation = (method.upper(), address.path)
            assert not (address.query or address.username or address.password or address.fragment)
            if operation == ('POST', PRICE):
                assert not self.price_attempted and not self.confirmation and not self.marker.exists()
                assert kwargs.get('json') == self.pricing and kwargs.get('data') is None
                self.price_attempted = True
            if operation == ('POST', UPLOAD):
                assert not args and kwargs.get('json') is None
                return await self.upload(session, kwargs.get('data'))
            if operation == ('POST', '/api/v3/' + self.scenario['model']):
                assert not args and kwargs.get('data') is None
                return await self.generate(session, kwargs.get('json'))
        return await super().request(session, method, url, *args, **kwargs)
