"""Actual #42 skill composer, official single-cover quote and one real generation."""
import asyncio
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlencode, urljoin, urlsplit

import aiohttp
from PIL import Image, ImageChops
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import mcp_commands, provider_admin
from ComfyArt.api.skill_size import cover_crop_to_lock
from ComfyArt.bot import run_store
from ComfyArt.bot.plan_quote import price_source
from ask_card_pages import read_page, wait_dock
from test_a_class_fullapp_e2e_911 import _bind_open_project
import replay as shared
from replay import LiveAudit, OUT, app_settings, asks, digest, journal, output_path, portable, real_host, save, wave_task, wavespeed, wire_body, ws_forward

ROOT = Path(__file__).resolve().parent
CASE = json.loads((ROOT / 'CASE.json').read_text())
MODEL = CASE['output']['model']
BRIEF = CASE['BRIEF']
LOCK = tuple(CASE['output']['pixels'])
APPROVAL_FILE = OUT / 'allow-start.json'
ONCE_FILE = ROOT / 'cover-media-attempted.json'
FROZEN_LOVART = ROOT.parent / 'comfyart-911-round4-assets/911/lovart-ai/ppt-visual' / CASE['lovart']['original_file']
RESTORE = Path(os.environ['AURA_CONTINUATION_DIR']) if os.environ.get('AURA_CONTINUATION_DIR') else None
REQUOTE = (
    '请按刚才已提交的风格、配色、页数、版式和参数选项，为那一张封面重新取价，请先展示报价等我确认。'
    '只做一张 16:9、2K 的正式 PPT 发布会封面。左侧主标题为「AURA·K」，副标题仅「新品发布会」，右侧是声学硬件产品。'
    '保持 Neo Editorial Studio 的网格和大留白、午夜深蓝与钴蓝配色。此页不放占位参数、页码、日期、地点或英文营销标题。'
    '章节和参数对比页留待以后。'
)


@pytest.fixture
def pinned(monkeypatch):
    for key, val in {'CASE': CASE, 'SKILL': CASE['skill'], 'BRIEF': BRIEF}.items():
        monkeypatch.setattr(shared, key, val)
    return shared.check_pins()


def check_frozen():
    assert digest(FROZEN_LOVART.read_bytes()) == CASE['lovart']['original_sha256']
    with Image.open(FROZEN_LOVART) as left:
        assert list(left.size) == CASE['lovart']['original_pixels']


def saved_chat(source):
    evidence = json.loads((source / 'live-cover-evidence.json').read_text())
    assert evidence['pin']['head'] == CASE['head']
    assert not evidence['wallet_delta_usd'] and not evidence['provider_generation_requests'] and not evidence['provider_tasks']
    assert set(CASE['answers']) <= set(evidence['intake']['choices'])
    assert len(evidence['price_http']) == 1 and evidence['price_http'][0]['amount_usd'] == .09
    state = source / 'pytest/test_cover_live0/user/__comfyart/data.db'
    with sqlite3.connect(f'file:{state}?mode=ro', uri=True) as db:
        project, = db.execute('select project from comfyart_chats where id=?', (evidence['chat'],)).fetchone()
        run, status, stage = db.execute('select id,status,status_detail from agent_runs where chat_id=?', (evidence['chat'],)).fetchone()
        assert status == 'paused' and stage == 'tool'
        paid = db.execute("select count(*) from agent_usage_events where kind='paid_call'").fetchone()[0]
        assert paid == 0
    return state, project, evidence['chat'], run, evidence


@pytest.fixture
async def cover_host(monkeypatch, fresh_user_dir):
    if RESTORE:
        import folder_paths
        state, _, _, _, _ = saved_chat(RESTORE)
        target = fresh_user_dir / 'user/__comfyart'
        target.mkdir(parents=True)
        with sqlite3.connect(f'file:{state}?mode=ro', uri=True) as src, sqlite3.connect(target / 'data.db') as dst:
            src.backup(dst)
        monkeypatch.setitem(folder_paths.STATE, 'base', fresh_user_dir)
        run_store.set_run_store(None)
    async for host in real_host.__wrapped__(monkeypatch):
        yield host


async def open_same_chat(p, host, ws_forward, monkeypatch):
    _, project, chat_id, _, _ = saved_chat(RESTORE)
    browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
    context = await browser.new_context(viewport={'width':1440,'height':900}, locale='zh-CN')
    await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
    await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
    page = await context.new_page()
    await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
    await page.goto(host + '?' + urlencode({'project': project, 'mode':'agent'}))
    await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
    await _bind_open_project(page)
    monkeypatch.setattr(mcp_commands, '_open_pages', lambda: dict(mcp_commands._pages))
    await page.locator('.lm-loader').wait_for(state='hidden', timeout=15000)
    if shared.MODE == 'dry':
        await page.get_by_test_id('ws-key-state').wait_for(timeout=12000)
        await page.locator('.ca-rename--key .ca-panel__secondary').click()
    await page.locator('.ca-agent .ca-split__chev').click()
    async with page.expect_response(lambda r: r.request.method == 'GET' and urlsplit(r.url).path.endswith(f'/chats/{chat_id}')) as opened:
        await page.locator('.ca-history__item').click()
    assert (await opened.value).ok
    assert set(s.get('type') for s in await page.evaluate('() => window.__caEditor.getCurrentPageShapes()')) <= {'frame'}
    [question] = [block for block in asks(chat_id) if block.get('kind') == 'question' and block.get('status') == 'answered']
    assert question['answers']['pages']['other_text'] == CASE['answers']['pages']
    assert not [block for block in asks(chat_id) if block.get('kind') == 'plan_quote']
    return browser, page


async def test_cover_restore_dry(cover_host, ws_forward, monkeypatch, pinned):
    assert shared.MODE == 'dry' and RESTORE and not any(shared.SECRETS)
    check_frozen()
    app_settings()
    posts = []
    async with async_playwright() as p:
        browser, page = await open_same_chat(p, cover_host, ws_forward, monkeypatch)
        try:
            page.on('request', lambda req: posts.append(req) if req.method == 'POST' else None)
            await page.locator('.ca-composer__input').fill(REQUOTE)
            await page.screenshot(path=str(OUT / 'dry-restored-chat.png'), mask=[page.get_by_test_id('ws-balance')], mask_color='#fff')
            assert not any(urlsplit(req.url).path.endswith(('/send','/answer','/continue','/wavespeed/run')) for req in posts)
            _, project, chat, run, prior = saved_chat(RESTORE)
            save('dry-cover.json', {'pin': pinned, 'brief': BRIEF, 'follow_up': REQUOTE, 'project': project, 'chat': chat, 'restored_run': run,
                                    'previous_intake': prior['intake'], 'expected_output': CASE['output'], 'send': 0, 'start': 0, 'provider_requests':0})
        finally:
            await browser.close()


async def test_cover_dry(real_host, ws_forward, monkeypatch, pinned):
    assert shared.MODE == 'dry' and not any(shared.SECRETS)
    check_frozen()
    app_settings()
    posts = []
    async with async_playwright() as p:
        browser, page = await shared.open_composer(p, real_host, ws_forward, monkeypatch)
        try:
            page.on('request', lambda req: posts.append(urlsplit(req.url).path) if req.method == 'POST' and urlsplit(req.url).path.endswith(('/send','/answer','/wavespeed/run')) else None)
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            assert await composer.input_value() == BRIEF
            assert '高级感 PPT 视觉' in await page.get_by_test_id('composer-skill-chip').inner_text()
            assert not await page.get_by_test_id('chat-inline-planquote').count()
            assert posts == []
            await page.screenshot(path=str(OUT / 'dry-frozen-cover.png'))
            save('dry-cover.json', {'pin': pinned, 'brief': BRIEF, 'skill': CASE['skill'], 'answers': CASE['answers'],
                                    'reference': CASE['lovart'], 'expected_output': CASE['output'], 'send': 0, 'start': 0, 'provider_requests': 0})
        finally:
            await browser.close()


OPTION_SIGNALS = {
    'style': r'Neo\s+Editorial\s+Studio',
    'palette': r'(?=.*(?:午夜|深蓝|藏青|midnight|navy))(?=.*(?:钴蓝|cobalt))',
    'pages': None,
    'layout': r'左(?:侧)?(?:文案|文|字|标题).*右(?:侧)?(?:产品|图|主体)',
    'copy': None,
    'data': r'(?:合理)?占位参数|合理.*(?:占位|模拟)|示例.*占位|placeholder',
}
TOPIC_SIGNALS = {
    'style': r'风格|设计语言|视觉调性|视觉方向|style',
    'palette': r'配色|色彩|色调|色系|颜色|用色|主色|palette',
    'pages': r'页数|页量|页范围|页面构成|封面范围|先做|先画|套数|page count',
    'layout': r'版式|构图|布局|版面|视觉重心|layout',
    'copy': r'文案|文字|标题内容|标题信息|copy',
    'data': r'数据来源|数据|占位|规格|参数|data',
}


EXTRA_ANSWERS = {
    'layout': '左侧标题与短副题，右侧声学硬件产品，采用 Neo Editorial Studio 的网格与留白。',
    'copy': '封面仅放品牌「AURA·K」与副标题「新品发布会」，不放规格、日期或地点。',
}


def topic(prompt, labels):
    direct = {role for role, pattern in TOPIC_SIGNALS.items() if re.search(pattern, prompt, re.I)}
    if 'pages' in direct and 'layout' in direct:
        return 'pages'
    if 'copy' in direct and 'data' in direct:
        if any(re.search(OPTION_SIGNALS['data'], label, re.I) for label in labels):
            return 'data'
        return 'copy'
    if len(direct) == 1:
        return direct.pop()
    options = {role for role, pattern in OPTION_SIGNALS.items() if pattern and any(re.search(pattern, label, re.I) for label in labels)}
    candidates = direct & options if direct else options
    assert len(candidates) == 1, f'Ambiguous frozen clarification topic: {prompt!r}'
    return candidates.pop()


async def answer_intake(page):
    question = await wait_dock(page, timeout=115000)
    advanced = question.locator('.ca-q__submit')
    choices = {}
    while True:
        snap = await read_page(question)
        assert snap['block_count'] and all(snap['placeholders'])
        assert snap['selected'] == [0] * snap['block_count'] and not await question.locator('.ca-q__rec').count()
        for i, (prompt, labels) in enumerate(zip(snap['prompts'], snap['labels'], strict=True)):
            role = topic(prompt, labels)
            assert role not in choices, f'Repeated intake role: {role}'
            if not choices:
                await question.screenshot(path=str(OUT / 'cover-question.png'))
            block = question.locator('.ca-q__block').nth(i)
            await block.evaluate("el => el.scrollIntoView({block:'nearest'})")
            options = block.locator('button.ca-q__opt')
            labels = labels[:await options.count()]
            pattern = OPTION_SIGNALS[role]
            match = next((j for j, label in enumerate(labels) if pattern and re.search(pattern, label, re.I)), None)
            if match is None:
                answer = {**CASE['answers'], **EXTRA_ANSWERS}[role]
                await block.locator('input.ca-q__input').fill(answer)
                choice = {'other': answer}
            else:
                await options.nth(match).click()
                choice = {'label': labels[match]}
            choices[role] = {'question': prompt, **choice}
        if '提交' in await advanced.inner_text():
            assert set(CASE['answers']) <= set(choices), choices
            break
        previous = await question.locator('.ca-q__prompt').first.text_content()
        await advanced.click()
        await page.wait_for_function("prev => document.querySelector('.ca-q__prompt')?.textContent !== prev", arg=previous)
    assert choices['pages']['other'] == CASE['answers']['pages']
    await question.screenshot(path=str(OUT / 'cover-question-answered.png'))
    async with page.expect_response(lambda r: r.request.method == 'POST' and urlsplit(r.url).path.endswith('/answer')) as action:
        await advanced.click()
    answered = await action.value
    body = answered.request.post_data_json
    assert answered.status == 202 and len(body['answers']) == len(choices)
    assert any(reply.get('other_text') == CASE['answers']['pages'] for reply in body['answers'].values())
    return {'choices': choices, 'answer': body, 'http': answered.status}


def slide_prompt(prompt):
    patterns = (r'AURA\s*[·•∙⋅]\s*K', r'新品发布会', r'封面|cover|title slide',
                r'排版|版式|标题|typograph|layout|headline|editorial', r'声学|acoustic|speaker|soundbar')
    return all(re.search(pattern, prompt, re.I) for pattern in patterns)


def validate_submit(model, body):
    assert model == MODEL
    assert body.get('aspect_ratio') == '16:9' and body.get('resolution') == '2k'
    assert all(body.get(k,1) == 1 for k in ('count','n','num_images'))
    assert not any(body.get(k) for k in ('image','images','reference_images','reference_videos','video','mask_image','last_image','size','width','height'))
    assert slide_prompt(body['prompt']), 'Provider payload lacks the actual launch presentation typography/layout.'


def test_submit_guard():
    prompt = 'Editorial launch cover layout with AURA·K, 新品发布会 subtitle, and a cobalt acoustic column.'
    valid = {'aspect_ratio': '16:9', 'resolution': '2k', 'prompt': prompt}
    validate_submit(MODEL, valid)
    assert topic('页数范围与版式重点', ['先只做封面']) == 'pages'
    assert topic('封面版式重点', ['左文右产品']) == 'layout'
    assert topic('页面文字与参数如何处理', ['只放品牌名与一句副标题']) == 'copy'
    assert topic('参数对比页的数据来源', ['用示例数值占位']) == 'data'
    for change in ({'aspect_ratio': '3:4'}, {'count': 2}, {'images': ['another']}, {'resolution': '1k'}, {'prompt': 'AURA·K acoustic speaker product photograph'}):
        with pytest.raises(AssertionError):
            validate_submit(MODEL, {**valid, **change})


def create_cover_audit(monkeypatch):
    provider = shared.LocalLlmProvider
    actual_quote = provider._quote_steps
    actual_pricer = provider._price_one
    audit = LiveAudit(monkeypatch)
    price_receipts = []

    async def capture_price(instance, model, inputs):
        answer = await actual_pricer(instance, model, inputs)
        amount, source, reason = price_source(answer)
        price_receipts.append({'model': model, 'inputs': dict(inputs), 'usd': amount, 'source': source, 'reason': reason})
        return answer

    async def capture_quote(instance, steps, lang, **kwargs):
        start = len(price_receipts)
        result = await actual_quote(instance, steps, lang, **kwargs)
        if result is not None:
            changes = price_receipts[start:]
            one_price = changes[0] if len(changes) == 1 else {}
            data = {'rows': [{'role': shared.TOOL_ROLES.get(line.key[0], line.key[0]), 'text': line.text,
                              'model': one_price.get('model'), 'usd': line.amount, 'price_source': line.source,
                              'units': line.units, 'unpriced': line.unpriced} for line in result.lines],
                    'steps': steps, 'authority': changes, 'total_usd': result.total,
                    'state': result.ask_spec()['price_state'], 'currency': result.currency}
            audit.quotes.append(data)
            journal('prepared_quote', data)
        return result

    monkeypatch.setattr(provider, '_price_one', capture_price)
    monkeypatch.setattr(provider, '_quote_steps', capture_quote)
    return audit


async def test_quote_schema(monkeypatch):
    provider_class = shared.LocalLlmProvider
    async def fixed_price(self, model, inputs):
        assert model == MODEL and inputs['ratio'] == '16:9'
        return .09, 'quote', ''
    monkeypatch.setattr(provider_class, '_price_one', fixed_price)
    monkeypatch.setattr(provider_class, '_quote_route', staticmethod(lambda action, args, position=0: (MODEL, {'ratio': '16:9', 'width': 2048, 'height': 1152, 'count': 1})))
    audit = create_cover_audit(monkeypatch)
    provider = provider_class(base_url=lambda: 'http://127.0.0.1')
    steps = [{'text': 'AURA·K 新品发布会 16:9 封面', 'tool': 'generate_image', 'arguments': {'ratio': '16:9', 'skill': CASE['skill'], 'count': 1,
              'prompt': 'AURA·K 新品发布会 Neo Editorial Studio stage cover, title and acoustic product on editorial grid'}}]
    result = await provider._quote_steps(steps, 'zh', active_skill=CASE['skill'], force_confirm=True)
    assert result.ask and result.ask_spec()['price_state'] == 'quote'
    [observed] = audit.quotes
    [row] = observed['rows']
    assert not hasattr(result.lines[0], 'routed_model') and not result.lines[0].key[1]
    assert row['model'] == MODEL and row['usd'] == .09
    assert len(observed['authority']) == 1
    quote_row(observed, result.ask_spec(), .09)


def create_media_guard(monkeypatch, audit):
    observe = aiohttp.ClientSession._request
    approved_token = None
    cover_posts = []

    def authorize(token):
        nonlocal approved_token
        approved_token = token

    async def guard(session, method, url, *args, **kwargs):
        parsed = urlsplit(str(url))
        if parsed.hostname != 'api.wavespeed.ai' or method.upper() != 'POST' or parsed.path == '/api/v3/model/price':
            return await observe(session, method, url, *args, **kwargs)
        model = parsed.path.removeprefix('/api/v3/')
        body = wire_body(kwargs)
        validate_submit(model, body)
        assert approved_token and audit.approved and 'still' in audit.approved, 'No provider generation before approving the verified native card.'
        assert len(cover_posts) == 0 and not ONCE_FILE.exists(), 'An identical cover submission was already attempted.'
        row = audit.approved['still']
        assert row['model'] == model and row['usd'] == shared.MEDIA_RESERVE and row['units'] == 1
        assert row['usd'] + audit.llm_cost_usd + audit.unresolved_llm_usd <= shared.AUTH_MAX
        item = {'pin': CASE['head'], 'approved_ask': approved_token, 'model': model, 'approved_usd': row['usd'], 'payload': body}
        with ONCE_FILE.open('x') as latch:
            json.dump(portable(item), latch, ensure_ascii=False, indent=2)
        cover_posts.append(item)
        # The qualified real media endpoint alone bypasses the shared poster-specific POST validation.
        response = await original(session, method, url, *args, allow_redirects=False, **kwargs)
        if response.ok:
            task, status = wave_task(await response.json(content_type=None))
            if task:
                audit.tasks['still'] = task
            journal('provider_submit', {'role': 'still', 'task_id': task, 'status': status, 'http': response.status, 'model': model})
        else:
            journal('provider_submit', {'role': 'still', 'status': 'unknown_or_rejected', 'http': response.status, 'model': model})
        return response

    original = RAW_REQUEST
    monkeypatch.setattr(aiohttp.ClientSession, '_request', guard)
    return authorize, cover_posts


RAW_REQUEST = aiohttp.ClientSession._request


def quote_row(data, pending, price):
    [step], [row] = data['steps'], data['rows']
    assert step['tool'] == 'generate_image' and row['role'] == 'still'
    assert row['model'] == MODEL and row['price_source'] == 'quote' and row['units'] == 1 and not row['unpriced']
    [official] = data['authority']
    assert official['model'] == MODEL and official['source'] == 'quote' and official['usd'] == price
    assert data['total_usd'] == row['usd'] == price and data['state'] == 'quote'
    assert pending['price_state'] == 'quote' and len(pending['lines']) == 1
    args = step['arguments']
    assert slide_prompt(args['prompt']) and not any(args.get(k) for k in ('refs','base','reference_images','image','images','mask'))
    assert args.get('count',1) == 1 and args.get('ratio',args.get('aspect_ratio','16:9')) == '16:9'
    return row


async def await_staged_approval(challenge):
    for _ in range(500):
        if APPROVAL_FILE.exists():
            assert json.loads(APPROVAL_FILE.read_text()) == challenge, 'Reviewed quote receipt does not match the pending native card.'
            return
        await asyncio.sleep(.5)
    raise AssertionError('Review did not confirm the exact quote before its normal expiry window. No media submitted.')


async def extract_canvas(page, host, audit):
    await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().some(s=>s.type==='image')", timeout=150000)
    await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}); }")
    await page.screenshot(path=str(OUT / 'recovered-cover-canvas.png'), mask=[page.get_by_test_id('ws-balance')], mask_color='#fff')
    [shape] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>{
      const a=window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id,asset:a?.id,src:a?.props.src,width:a?.props.w,height:a?.props.h};
    })""")
    assert (shape['width'],shape['height']) == LOCK
    result = await page.request.get(urljoin(host, output_path(shape)))
    assert result.ok
    delivered = await result.body()
    (OUT / 'cover-delivered.png').write_bytes(delivered)
    original = (OUT / 'still-original.png').read_bytes()
    with Image.open(BytesIO(original)) as raw, Image.open(BytesIO(delivered)) as fitted:
        assert raw.width > raw.height and fitted.size == LOCK
        rebuilt, normalization = (original, None) if raw.size == LOCK else cover_crop_to_lock(original, *LOCK)
        with Image.open(BytesIO(rebuilt)) as expected:
            same_pixels = ImageChops.difference(expected.convert('RGB'), fitted.convert('RGB')).getbbox() is None
        assert same_pixels
        assert digest(original) == audit.originals['still']['sha256']
        return {'shape': shape, 'raw_pixels': raw.size, 'raw_sha256': digest(original), 'delivered_sha256': digest(delivered),
                'recomputed_sha256': digest(rebuilt), 'normalization': normalization, 'decoded_pixels_match': same_pixels}


async def test_cover_live(cover_host, ws_forward, monkeypatch, pinned):
    assert shared.MODE == 'live' and os.environ.get('AURA_LIVE_AUTHORIZED') == 'yes' and all(shared.SECRETS[:2])
    assert not ONCE_FILE.exists(), 'A prior identical media attempt exists; preserve and reconcile it.'
    check_frozen()
    dry = json.loads(Path(os.environ['AURA_DRY_EVIDENCE']).read_text())
    assert dry['pin'] == pinned and dry['provider_requests'] == 0 and dry['expected_output'] == CASE['output']
    calibrated = json.loads((ROOT / 'free-official-price.json').read_text())
    assert calibrated['provider_generation_requests'] == 0 and calibrated['model'] == MODEL
    assert calibrated['input'] == {'aspect_ratio':'16:9','resolution':'2k'}
    assert calibrated['usd'] == shared.MEDIA_RESERVE < shared.AUTH_MAX
    if os.environ.get('AURA_CARRIED_EVIDENCE'):
        prior = json.loads(Path(os.environ['AURA_CARRIED_EVIDENCE']).read_text())
        assert prior['pin'] == pinned and not prior['provider_generation_requests'] and not prior['wallet_delta_usd']
        assert prior['llm_cost_usd'] == shared.PRIOR_PLANNER
    app_settings()
    route = provider_admin.llm_route()
    assert route and route.get('provider') == 'deepseek' and route.get('adapter') == 'deepseek_official'
    audit = create_cover_audit(monkeypatch)
    authorize, cover_posts = create_media_guard(monkeypatch, audit)
    wallet, _ = wavespeed.key_source()
    data = {'pin': pinned, 'brief': BRIEF, 'state': 'incomplete', 'browser_http': [], 'calibrated': calibrated}
    async with async_playwright() as p:
        if RESTORE:
            browser, page = await open_same_chat(p, cover_host, ws_forward, monkeypatch)
            _, project, original_chat, original_run, restored = saved_chat(RESTORE)
            assert dry['chat'] == original_chat and dry['project'] == project
            data['restored'] = {'project': project, 'chat': original_chat, 'run': original_run, 'requoted': True}
            prompt = REQUOTE
        else:
            browser, page = await shared.open_composer(p, cover_host, ws_forward, monkeypatch)
            prompt = BRIEF
        def capture(response):
            path = urlsplit(response.url).path
            if response.request.method == 'POST' and path.endswith(('/send','/answer','/wavespeed/run','/mcp_command_result')):
                data['browser_http'].append({'path':path,'http':response.status,'body':portable(response.request.post_data_json)})
        page.on('response', capture)
        try:
            before = await wavespeed.fetch_balance(wallet)
            composer = page.locator('.ca-composer__input')
            await composer.fill(prompt)
            async with page.expect_response(lambda r: r.request.method == 'POST' and urlsplit(r.url).path.endswith('/send')) as action:
                await composer.press('Enter')
            sent = await action.value
            chat = urlsplit(sent.url).path.split('/')[-2]
            body = sent.request.post_data_json
            assert sent.status == 200 and body['text'] == prompt and not body.get('refs')
            data['chat'] = chat
            if RESTORE:
                assert chat == original_chat
                data['intake'] = restored['intake']
            else:
                data['intake'] = await answer_intake(page)
            assert not ONCE_FILE.exists() and not cover_posts
            card = page.get_by_test_id('chat-inline-planquote')
            await card.wait_for(timeout=120000)
            await card.screenshot(path=str(OUT / 'cover-single-quote.png'))
            [pending] = [block for block in asks(chat) if block.get('kind') == 'plan_quote' and block.get('status') == 'pending']
            [priced] = audit.quotes
            row = quote_row(priced,pending,calibrated['usd'])
            assert any(v['model'] == MODEL and v['input'].get('aspect_ratio') == '16:9' and v['input'].get('resolution') == '2k'
                       and v['amount_usd'] == calibrated['usd'] for v in audit.price_http)
            assert not ONCE_FILE.exists() and not cover_posts
            assert row['usd'] + audit.llm_cost_usd + audit.unresolved_llm_usd <= shared.AUTH_MAX
            challenge = {'head': CASE['head'], 'ask_id': pending['ask_id'], 'usd': row['usd'], 'model': row['model']}
            save('cover-approval-ready.json', {'exact_browser_release_challenge': challenge, 'quote': priced, 'intake': data['intake'],
                                             'preconfirm_paid_requests':0,'planner_usd_so_far':audit.llm_cost_usd,'case_maximum_usd':shared.AUTH_MAX})
            await await_staged_approval(challenge)
            audit.approved = {'still': row}
            authorize(pending['ask_id'])
            async with page.expect_response(lambda r: r.request.method == 'POST' and urlsplit(r.url).path.endswith(f"/{pending['ask_id']}/answer")) as ok:
                await card.get_by_test_id('chat-inline-confirm-ok').click()
            started = await ok.value
            assert started.status == 202 and started.request.post_data_json['selected'] == ['start']
            data['start'] = {'http':started.status, 'ask_id':pending['ask_id']}
            for _ in range(900):
                if audit.terminal:
                    break
                await asyncio.sleep(.5)
            assert len(audit.terminal) == 1
            assert len(cover_posts) == 1 and set(audit.tasks) == {'still'}, 'Do not resubmit an accepted or unknown job.'
            data['canvas'] = await extract_canvas(page, cover_host, audit)
            done, = audit.terminal
            check = done['self_check']
            assert (check['expected'],check['generated'],check['placed'],check['missing']) == (1,1,1,0)
            assert done['status'] == 'done' and done['run']['stop']['code'] == 'done' and not done['error']
            assert len([a for a in asks(chat) if a.get('kind') == 'plan_quote']) == 1
            data['state'] = 'delivered'
        finally:
            if 'before' in locals():
                try:
                    data['wallet_delta_usd'] = round(before - await wavespeed.fetch_balance(wallet), 9)
                except Exception as exc:
                    data['wallet_observer'] = type(exc).__name__
            save('live-cover-evidence.json', {**data, **audit.evidence(), 'provider_generation_requests':len(cover_posts)})
            if data['state'] != 'delivered':
                await page.screenshot(path=str(OUT / 'cover-diagnostic.png'), timeout=6000, mask=[page.get_by_test_id('ws-balance')], mask_color='#fff')
            await browser.close()
