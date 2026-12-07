"""Native browser file drop, attachment cancellation, and saved project references."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urljoin, urlsplit

from playwright.async_api import async_playwright, expect

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward  # noqa: F401
import reference_panel_replay as scenario

OUT = Path(os.environ['PACKAGING_QA_OUT'])
ORIGINALS = Path(os.environ['DROP_REFERENCE_ARCHIVE'])
PERSON = 'person-input.png'
GARMENT = 'garment-input.png'
ROLES = (PERSON, GARMENT)
HASHES = {PERSON: '008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4',
          GARMENT: 'fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165'}
NOTES = {PERSON: '图一：人物身份与脸部参考。', GARMENT: '图二：服装款式和版型参考。'}
CANVAS_NOTE = '服装款式参考，来自当前画布原图。'


def project_id(url):
    [ident] = parse_qs(urlsplit(url).query)['project']
    return ident


async def panel_cards(page, count):
    panel = page.get_by_test_id('project-references')
    if not await panel.is_visible():
        await page.get_by_test_id('project-reference-toggle').click()
    await expect(panel).to_be_visible()
    cards = panel.get_by_test_id('project-reference-card')
    await expect(cards).to_have_count(count)
    return panel, cards


def card_of(cards, filename):
    return cards.filter(has_text=filename)


async def note(card, value):
    control = card.get_by_test_id('project-reference-note')
    await control.click()
    entry = card.get_by_test_id('project-reference-note-input')
    await entry.fill(value)
    await entry.press('Enter')
    await expect(control).to_have_text(value)


async def assert_bytes(page, src, expected):
    response = await page.request.get(urljoin(page.url, src))
    assert response.ok and response.headers.get('content-type') == 'image/png'
    raw = await response.body()
    digest = sha256(raw).hexdigest()
    assert digest == HASHES[expected]
    return {'sha256': digest, 'mime': 'image/png', 'bytes': len(raw)}


def saved_filename(row):
    return row.get('name') or parse_qs(urlsplit(row['src']).query)['filename'][0]


async def wait_saved_references(page, expected):
    url = urljoin(page.url, f'/api/comfyart/projects/{project_id(page.url)}')
    for _ in range(80):
        result = await page.request.get(url)
        assert result.ok
        doc = (await result.json())['document']['store']['document:document']
        entries = doc.get('meta', {}).get('references', [])
        state = {saved_filename(entry): (entry.get('source'), entry.get('notes') or '') for entry in entries}
        if len(entries) == len(expected) and state == expected:
            return {saved_filename(e): e for e in entries}
        await asyncio.sleep(.1)
    raise AssertionError(f'Persisted reference state diverged: {state!r} expected {expected!r}')


async def drag_from_browser(page, files, *, drop):
    """Use Chromium's native drag dispatcher with browser-owned Files, rather than paste or an input setter."""
    composer = page.locator('.ca-composer__input')
    await expect(composer).to_be_visible()
    box = await composer.bounding_box()
    assert box
    cursor = {'x': box['x'] + box['width'] / 2, 'y': box['y'] + box['height'] / 2}
    data = {'items': [], 'files': [str(file) for file in files], 'dragOperationsMask': 1}
    cdp = await page.context.new_cdp_session(page)
    for event in ('dragEnter', 'dragOver', 'drop' if drop else 'dragCancel'):
        await cdp.send('Input.dispatchDragEvent', {'type': event, **cursor, 'data': data})
    await cdp.detach()


async def test_reference_drop_cancel_remove_and_readmit(local_app, mock_ws, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        scenario.PIN[k] for k in ('head', 'tree', 'dist')]
    files = [ORIGINALS / filename for filename in ROLES]
    for path in files:
        assert sha256(path.read_bytes()).hexdigest() == HASHES[path.name]
    shared.write_settings(**scenario.PROFILE)
    evidence = {'pins': scenario.PIN, 'test_scope': 'desktop native file drop and project-reference lifecycle', 'browser_posts': []}
    prohibited = re.compile(r'/(send|answer|continue|wavespeed/run)(?:\?|$)')
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        page = await scenario.setup_page(browser, {'width': 1440, 'height': 900}, ws_forward)
        await page.route(prohibited, lambda route: route.abort() if route.request.method == 'POST' else route.continue_())
        page.on('request', lambda req: evidence['browser_posts'].append(urlsplit(req.url).path)
                if req.method == 'POST' and re.search(r'/(send|answer|continue|wavespeed/run|upload/image)$', urlsplit(req.url).path) else None)
        await page.add_init_script("""window.__qaDropEvents=[];
            document.addEventListener('drop', e => {
                if (e.target instanceof Element && e.target.closest('.ca-composer'))
                    window.__qaDropEvents.push({trusted:e.isTrusted, names:Array.from(e.dataTransfer.files, f=>f.name)});
            }, true);""")
        try:
            await scenario.open_crayon(page, local_app, monkeypatch)
            chips = scenario.loose_capsule(page)
            await drag_from_browser(page, files, drop=False)
            assert await page.evaluate('window.__qaDropEvents') == []
            assert not evidence['browser_posts'] and not await shared.canvas_images(page)
            await expect(chips).to_have_count(0)
            assert await page.get_by_test_id('project-reference-card').count() == 0
            evidence['cancelled_drag'] = {'trusted_drop_events': 0, 'upload_posts': 0, 'draft_chips': 0, 'canvas_images': 0}

            await drag_from_browser(page, files, drop=True)
            await expect(chips).to_have_count(2)
            panel = page.get_by_test_id('project-references')
            await expect(panel).to_be_visible()
            cards = panel.get_by_test_id('project-reference-card')
            await expect(cards).to_have_count(2)
            assert await page.evaluate('window.__qaDropEvents') == [{'trusted': True, 'names': list(ROLES)}]
            assert await chips.evaluate_all('nodes => nodes.map(node => node.title)') == list(ROLES)
            receipts = {}
            for index, filename in enumerate(ROLES):
                src = await chips.nth(index).locator('img').get_attribute('src')
                receipts[filename] = await assert_bytes(page, src, filename)
                await note(card_of(cards, filename), NOTES[filename])
            assert not await shared.canvas_images(page)
            evidence['drop'] = {'browser_trusted': True, 'chip_order': list(ROLES),'project_reference_cards': 2,
                                'canvas_images': 0, 'originals': receipts}
            await page.screenshot(path=str(OUT / '01-two-references-staged.png'))

            garment = card_of(cards, GARMENT)
            await garment.get_by_test_id('project-reference-attach').click()
            await expect(chips).to_have_count(1)
            assert await chips.first.get_attribute('title') == PERSON
            await expect(garment.get_by_test_id('project-reference-attach')).to_have_attribute('aria-pressed', 'false')
            await expect(cards).to_have_count(2)
            originals = await wait_saved_references(page, {name: ('upload', NOTES[name]) for name in ROLES})
            evidence['cancel_attachment'] = {'draft_chips': 1, 'preserved_shelf_cards': 2, 'remaining_role': 'person'}
            project = project_id(page.url)
            await page.reload()
            await page.locator('.lm-loader').wait_for(state='detached', timeout=10000)
            assert project_id(page.url) == project
            panel, cards = await panel_cards(page, 2)
            await expect(chips).to_have_count(1)
            assert await chips.first.get_attribute('title') == PERSON
            await expect(card_of(cards, GARMENT).get_by_test_id('project-reference-attach')).to_have_attribute('aria-pressed', 'false')
            reopened = await wait_saved_references(page, {name: ('upload', NOTES[name]) for name in ROLES})
            assert all(reopened[name]['src'] == originals[name]['src'] for name in ROLES)
            for filename in ROLES:
                await expect(card_of(cards, filename).get_by_test_id('project-reference-note')).to_have_text(NOTES[filename])
            evidence['reopen'] = {'same_project': True, 'sources_and_role_notes': True,
                                  'draft_role_names': [PERSON], 'cancelled_garment_stayed_detached': True}

            garment = card_of(cards, GARMENT)
            await garment.get_by_test_id('project-reference-attach').click()
            await expect(chips).to_have_count(2)
            await garment.get_by_test_id('project-reference-menu').click()
            await page.get_by_role('button', name='放到画布', exact=True).click()
            canvas_image = page.locator('.tl-shape img.tl-image')
            await expect(canvas_image).to_have_count(1)
            await canvas_image.evaluate('(img) => img.decode()')
            [shape] = await shared.canvas_images(page)
            receipt = await assert_bytes(page, shape['src'], GARMENT)
            await garment.get_by_test_id('project-reference-menu').click()
            await page.locator('.ca-menu:visible').get_by_role('button', name='移除', exact=True).click()
            await expect(cards).to_have_count(1)
            await expect(chips).to_have_count(1)
            assert await chips.first.get_attribute('title') == PERSON
            await wait_saved_references(page, {PERSON: ('upload', NOTES[PERSON])})
            assert (await shared.canvas_images(page))[0]['id'] == shape['id']
            evidence['delete'] = {'shelf_cards': 1, 'draft_role_names': [PERSON], 'existing_canvas_shape_retained': True,
                                  'kept_other_role_note': True, 'same_garment_original': receipt}

            await page.reload()
            await page.locator('.lm-loader').wait_for(state='detached', timeout=10000)
            panel, cards = await panel_cards(page, 1)
            await expect(chips).to_have_count(1)
            assert await chips.first.get_attribute('title') == PERSON
            assert (await shared.canvas_images(page))[0]['id'] == shape['id']
            await canvas_image.click()
            await panel.get_by_test_id('project-reference-add').click()
            await page.get_by_role('button', name='添加选中的 1 张图片', exact=True).click()
            await expect(cards).to_have_count(2)
            garment = card_of(cards, GARMENT)
            await note(garment, CANVAS_NOTE)
            persisted = await wait_saved_references(page, {PERSON: ('upload', NOTES[PERSON]), GARMENT: ('canvas', CANVAS_NOTE)})
            assert persisted[GARMENT]['src'] == shape['src']
            assert await assert_bytes(page, persisted[GARMENT]['src'], GARMENT) == receipts[GARMENT]
            await expect(chips).to_have_count(1)
            assert await chips.first.get_attribute('title') == PERSON
            evidence['readmit_existing_canvas_source'] = {'source': 'canvas', 'same_original_bytes': True,
                                                         'draft_role_names': [PERSON], 'canvas_images': 1, 'source_role_note': CANVAS_NOTE}
            assert len(evidence['browser_posts']) == 2 and all(path.endswith('/upload/image') for path in evidence['browser_posts'])
            assert not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads']
            await page.screenshot(path=str(OUT / '02-restored-canvas-reference.png'))
            evidence['passed'] = True
        finally:
            evidence['supplier'] = {key: len(mock_ws[key]) for key in ('quotes', 'submits', 'uploads')}
            shared.save('EVIDENCE.json', evidence)
            await browser.close()
