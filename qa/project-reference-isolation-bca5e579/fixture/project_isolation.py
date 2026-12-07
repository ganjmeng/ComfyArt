"""Desktop paste and project isolation. Nothing is sent to the planner or supplier."""
import asyncio
from base64 import b64encode
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from playwright.async_api import async_playwright, expect

import loopback_fixture as shared
import reference_panel_replay as scenario
from loopback_fixture import local_app, mock_ws, ws_forward  # noqa: F401

OUT = Path(os.environ['PACKAGING_QA_OUT'])
NOTE = '项目 A 人物身份参考，保留眼镜。'


def project_id(url):
    [ident] = parse_qs(urlsplit(url).query)['project']
    return ident


def reopen_url(url):
    current = urlsplit(url)
    return urlunsplit(current._replace(query=urlencode({'project': project_id(url)}), fragment=''))


async def open_panel(page):
    panel = page.get_by_test_id('project-references')
    if not await panel.is_visible():
        await page.get_by_test_id('project-reference-toggle').click()
    await expect(panel).to_be_visible()
    return panel


async def persisted_reference(page, project, original):
    url = urljoin(page.url, f'/api/comfyart/projects/{project}')
    for _ in range(75):
        response = await page.request.get(url)
        assert response.ok
        payload = await response.json()
        doc = payload['document']['store']['document:document']
        group = doc.get('meta', {}).get('references', [])
        if len(group) == 1 and group[0].get('src') == original and group[0].get('notes') == NOTE:
            return
        await asyncio.sleep(.1)
    raise AssertionError('A project autosave did not store the only reference and its note')


async def test_project_references_paste_and_isolation(local_app, mock_ws, ws_forward, monkeypatch):
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
    assert actual == [scenario.PIN[k] for k in ('head', 'tree', 'dist')]
    shared.write_settings(**scenario.PROFILE)
    evidence = {'pins': scenario.PIN, 'viewport': [1440, 900], 'browser_actions': []}
    forbidden = re.compile(r'/(send|answer|continue|wavespeed/run)(?:\?|$)')
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        page = await scenario.setup_page(browser, {'width': 1440, 'height': 900}, ws_forward)
        await page.route(forbidden, lambda route: route.abort() if route.request.method == 'POST' else route.continue_())
        page.on('request', lambda req: evidence['browser_actions'].append(urlsplit(req.url).path)
                if req.method == 'POST' and re.search(r'/(send|answer|continue|wavespeed/run|upload/image)$', urlsplit(req.url).path) else None)
        try:
            await scenario.open_crayon(page, local_app, monkeypatch)
            a_url = reopen_url(page.url)
            a_id = project_id(a_url)
            composer = page.locator('.ca-composer__input')
            await composer.focus()
            # A deterministic image ClipboardEvent uses the same browser handler as Ctrl+V, without OS clipboard permissions.
            intercepted = await composer.evaluate("""(field, fixture) => {
                const bytes = Uint8Array.from(atob(fixture.body), value => value.charCodeAt(0));
                const clipboard = new DataTransfer();
                clipboard.items.add(new File([bytes], fixture.filename, {type: 'image/png'}));
                const event = new ClipboardEvent('paste', {clipboardData: clipboard, bubbles: true, cancelable: true});
                field.dispatchEvent(event);
                return event.defaultPrevented;
            }""", {'body': b64encode(scenario.frozen.REF.read_bytes()).decode(), 'filename': scenario.frozen.REF.name})
            assert intercepted
            panel, card = await scenario.one_reference_panel(page)
            chip = scenario.loose_capsule(page)
            await expect(chip).to_have_count(1)
            original = await chip.locator('img').get_attribute('src')
            receipt = await scenario.stored_reference(page, original)
            assert not await shared.canvas_images(page)
            assert [path for path in evidence['browser_actions'] if path.endswith('/upload/image')] and len(evidence['browser_actions']) == 1
            await card.get_by_test_id('project-reference-note').click()
            entry = card.get_by_test_id('project-reference-note-input')
            await entry.fill(NOTE)
            await entry.press('Enter')
            await expect(card.get_by_test_id('project-reference-note')).to_have_text(NOTE)
            await persisted_reference(page, a_id, original)
            evidence['paste'] = {'method': 'image/png ClipboardEvent on Composer', 'reference': receipt,
                                 'clipboard_event_consumed': True, 'project_shelf_cards': 1, 'loose_chips': 1,
                                 'canvas_images': 0, 'browser_upload_posts': 1, 'project_note_persisted': True}

            await page.goto(local_app)
            await page.get_by_test_id('rail-new').click()
            await expect(composer).to_be_visible(timeout=16000)
            await page.locator('.lm-loader').wait_for(state='detached', timeout=10000)
            b_id = project_id(page.url)
            assert a_id != b_id
            panel_b = await open_panel(page)
            await expect(panel_b.get_by_test_id('project-reference-card')).to_have_count(0)
            await expect(chip).to_have_count(0)
            assert not await shared.canvas_images(page)
            await composer.fill('@')
            at_menu = page.get_by_test_id('at-menu')
            await expect(at_menu).to_be_visible()
            await expect(at_menu.locator('[data-at-group="references"]')).to_have_count(0)
            await expect(at_menu.get_by_role('button', name=scenario.frozen.REF.name, exact=True)).to_have_count(0)
            evidence['project_b'] = {'different_from_a': True, 'shelf_cards': 0, 'loose_chips': 0,
                                     'canvas_images': 0, 'prepared_reference_at_entries': 0}

            await page.goto(a_url)
            await expect(composer).to_be_visible(timeout=16000)
            await page.locator('.lm-loader').wait_for(state='detached', timeout=10000)
            assert project_id(page.url) == a_id
            await open_panel(page)
            _, restored = await scenario.one_reference_panel(page)
            await expect(restored.get_by_test_id('project-reference-note')).to_have_text(NOTE)
            await persisted_reference(page, a_id, original)
            assert not await shared.canvas_images(page)
            restored_image = restored.locator('img').first
            await expect(restored_image).to_be_visible()
            assert await restored_image.evaluate('(img) => img.decode().then(() => img.naturalWidth)') > 0
            await composer.fill('@')
            await expect(page.get_by_test_id('at-menu').locator('[data-at-group="references"]')
                         .get_by_role('button', name=scenario.frozen.REF.name, exact=True)).to_be_visible()
            evidence['return_to_a'] = {'same_project': True, 'shelf_cards': 1, 'original_url_matches': True,
                                       'note_matches': True, 'reference_decoded': True, 'reference_at_entry_visible': True,
                                       'canvas_images': 0, 'loose_chips_observed': await chip.count()}
            assert len(evidence['browser_actions']) == 1
            assert not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads']
            evidence['passed'] = True
        finally:
            evidence['supplier_counts'] = {key: len(mock_ws[key]) for key in ('quotes', 'submits', 'uploads')}
            shared.save('evidence.json', evidence)
            await browser.close()
