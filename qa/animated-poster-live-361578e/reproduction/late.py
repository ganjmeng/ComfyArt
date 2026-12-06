"""Restore an existing paid native holder. No planner, submit, or upload is allowed."""
from pathlib import Path
import json
import os
import re
import shutil
import sqlite3
from urllib.parse import urlencode, urljoin, urlsplit

import aiohttp
from playwright.async_api import async_playwright
import pytest

from recover import DELIVERY, LINEAGE, PROJECT, STILL_ASSET, STILL_SHAPE, TASK
from replay import LOCAL, OUT, LiveAudit, app_settings, check_pins, digest, output_path, repository_app, save, ws_forward
from ComfyArt.bot import run_store

RECOVERY = Path(os.environ['POSTER_RECOVERY_DIR'])
STATE = RECOVERY / 'pytest/test_recovery_live0'
PROVIDER_RESULT = json.loads((RECOVERY / 'provider-original-recovery.json').read_text())
MOTION = PROVIDER_RESULT['task_id']
HOLDER = 'shape:Hng4tqwVGvgekdMQvfQEg'


@pytest.fixture
async def late_host(monkeypatch, fresh_user_dir):
    import folder_paths
    from server import PromptServer

    state_dir = STATE / 'user/__comfyart'
    source = state_dir / 'data.db'
    target = fresh_user_dir / 'user/__comfyart'
    target.mkdir(parents=True)
    with sqlite3.connect(f'file:{source}?mode=ro', uri=True) as src, sqlite3.connect(target / 'data.db') as dst:
        snapshot, = src.execute('select snapshot from comfyart_projects where id=?', (PROJECT,)).fetchone()
        assert all(value in snapshot for value in (STILL_SHAPE, STILL_ASSET, HOLDER, 'ws:' + MOTION))
        src.backup(dst)
    ledger = state_dir / 'generation_runs.json'
    assert MOTION in ledger.read_text()
    shutil.copyfile(ledger, target / ledger.name)
    (fresh_user_dir / 'output/wavespeed').mkdir(parents=True)
    static = STATE / 'output/wavespeed' / DELIVERY
    assert digest(static.read_bytes()) == LINEAGE['delivered_sha256']
    shutil.copyfile(static, fresh_user_dir / 'output/wavespeed' / static.name)
    monkeypatch.setitem(folder_paths.STATE, 'base', fresh_user_dir)
    run_store.set_run_store(None)
    async for url in repository_app.__wrapped__(None, monkeypatch):
        monkeypatch.setattr(PromptServer.instance, 'port', urlsplit(url).port)
        yield url


async def test_late_delivery(late_host, ws_forward, monkeypatch):
    app_settings()
    audit = LiveAudit(monkeypatch, existing_still={'task': TASK, 'originals': {'placed_sha256': LINEAGE['delivered_sha256']}})
    audit.tasks['motion'] = MOTION
    observe = aiohttp.ClientSession._request
    upstream_poll = '/api/v3/predictions/' + MOTION + '/result'
    remote = []

    async def read_only(session, method, url, *args, **kwargs):
        parsed = urlsplit(str(url))
        if parsed.hostname not in LOCAL:
            kind = None
            if parsed.hostname == 'api.wavespeed.ai' and parsed.path == upstream_poll:
                kind = 'task_poll'
            elif str(url) in audit.allowed_cdn:
                kind = 'media_fetch'
            elif parsed.hostname == 'api.wavespeed.ai' and parsed.path in {'/api/v3/models', '/api/v3/balance'}:
                kind = 'startup_read'
            elif parsed.hostname == 'api.deepseek.com' and parsed.path in {'/models', '/v1/models'}:
                kind = 'startup_read'
            allowed = method.upper() == 'GET' and kind is not None
            remote.append({'method': method, 'kind': kind, 'allowed': allowed})
            assert allowed, 'Provider writes and any other task fetches are prohibited.'
        return await observe(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, '_request', read_only)
    browser_routes = []
    evidence = {'pin': check_pins(), 'project': PROJECT, 'original_holder': HOLDER, 'task': MOTION, 'observed': False}
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1600, 'height': 1000}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on('request', lambda req: browser_routes.append((req.method, urlsplit(req.url).path)))
        try:
            await page.goto(late_host + '?' + urlencode({'project': PROJECT, 'mode': 'agent'}))
            await page.wait_for_function("id => Boolean(window.__caEditor?.getShape(id))", arg=STILL_SHAPE, timeout=25000)
            await page.wait_for_function("""() => {
              const types=window.__caEditor.getCurrentPageShapes().map(s=>s.type);
              return types.includes('image') && types.includes('video');
            }""", timeout=160000)
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}); }")
            media = page.locator('video.tl-video').last
            await media.hover()
            await page.wait_for_function("() => Array.from(document.querySelectorAll('video')).some(v=>v.readyState>=2)", timeout=25000)
            await media.evaluate('(v) => { v.pause(); v.currentTime=Math.min(3,v.duration/2); }')
            await page.wait_for_function("() => Array.from(document.querySelectorAll('video')).some(v=>!v.seeking && v.currentTime>=2.9)", timeout=8000)
            evidence['playing_media'] = await media.evaluate('(v) => ({readyState:v.readyState,currentTime:v.currentTime,duration:v.duration,width:v.videoWidth,height:v.videoHeight})')
            await page.screenshot(path=str(OUT / 'reopened-native-canvas.png'))
            shapes = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s=>['video','image'].includes(s.type)).map(s=>{
              const a=window.__caEditor.getAsset(s.props.assetId);
              return {shape:s.id,asset:a?.id,kind:s.type,src:a?.props.src,width:a?.props.w,height:a?.props.h};
            })""")
            assert len(shapes) == 2
            by_kind = {s['kind']: s for s in shapes}
            assert by_kind['image']['shape'] == STILL_SHAPE and by_kind['image']['asset'] == STILL_ASSET
            hashes = {'image': LINEAGE['delivered_sha256'], 'video': PROVIDER_RESULT['sha256']}
            for kind, media_shape in by_kind.items():
                receipt = await page.request.get(urljoin(late_host, output_path(media_shape)))
                media_shape['sha256'] = digest(await receipt.body())
                assert receipt.ok and media_shape['sha256'] == hashes[kind]
            assert audit.originals['motion']['placed_sha256'] == PROVIDER_RESULT['sha256']
            evidence.update(observed=True, canvas=shapes)
        finally:
            prohibited = [path for method, path in browser_routes if method == 'POST' and (path.endswith(('/send','/answer')) or '/wavespeed/run' in path)]
            evidence.update(upstream=remote, prohibited_browser_post=prohibited, new_quotes=len(audit.quotes), new_llm_calls=len(audit.usage),
                            new_uploads=len(audit.uploads), new_provider_write_count=sum(r['method'] != 'GET' for r in remote))
            save('native-late-delivery.json', evidence)
            if not evidence['observed']:
                await page.screenshot(path=str(OUT / 'reopened-diagnostic.png'), timeout=6000)
            await browser.close()
            assert not prohibited and not audit.quotes and not audit.usage and not audit.uploads
