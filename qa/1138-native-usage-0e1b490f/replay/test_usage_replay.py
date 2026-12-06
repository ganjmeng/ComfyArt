"""Run the archived #45 native replay and verify the complete Usage history."""
from decimal import Decimal
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
import pytest

import replay
import test_archived_package as archived
from replay import OUT, real_host, save, ws_forward

PINS = json.loads(Path(os.environ['POSTER_ENFORCED_PINS']).read_text())
EXPECT_USAGE_COUNT = int(os.environ['POSTER_EXPECT_USAGE_COUNT'])
STILL_SOURCE_SHA = '994283b32545e44edf934cf989d0baf7e74bc5b8d3e5c60a06db7272a39da1e6'
STILL_DELIVERED_SHA = '75b8555ade578f4fda2aa088cf9d530f201e50ec6acebfe0cb16d40a43ea881e'
VIDEO_SHA = '64c19896216fbc9886b5fc6323f41827b13c7eb36be22faa9751c06ee2dad3d8'
SUPPLIER_ROWS = {
    'text_to_image': (archived.MODELS[0], Decimal('0.09')),
    'image_to_video': (archived.MODELS[1], Decimal('1.296')),
}
LOGICAL_ROWS = {'generate_image': Decimal('0.09'), 'animate_image': Decimal('1.296')}


def settled(usage):
    return sorted((row['tool'], row['detail'], Decimal(str(row['amount_usd']))) for row in usage['items'])


async def test_whole_usage_history(real_host, ws_forward, monkeypatch):
    assert EXPECT_USAGE_COUNT in (2, 4)
    assert PINS.keys() == {'head','tree','dist'}
    if EXPECT_USAGE_COUNT == 4:
        assert PINS['head'] == '361578e3277800a08764a503c5bf30c144061d10'
    monkeypatch.setattr(replay, 'CASE', {**replay.CASE, **PINS})
    assert replay.check_pins() == PINS
    stubs = archived.make_stubs
    save_canvas = archived.save_canvas
    ui = {}

    async def loopback_with_wallet():
        routes = await stubs()
        async def dummy_balance(request):
            assert request.headers.get('Authorization') == 'Bearer loopback-stub'
            return web.json_response({'code': 200, 'data': {'balance': 20}})
        routes[0].app.router.add_get('/api/v3/balance', dummy_balance)
        return routes

    async def inspect_canvas_and_usage(page, host, audit):
        shapes = await save_canvas(page, host, audit)
        await page.get_by_role('button', name='设置', exact=True).click()
        async with page.expect_response(lambda r: r.request.method == 'GET' and urlsplit(r.url).path.endswith('/comfyart/usage')) as reply:
            await page.get_by_test_id('settings-usage').click()
        result = await reply.value
        assert result.ok
        usage = await result.json()
        assert usage['total'] > 0
        await page.wait_for_function("n => document.querySelectorAll('[data-testid=usage-row]').length === n", arg=len(usage['items']))
        table = page.locator('.ca-usage')
        await table.screenshot(path=str(OUT/'usage-visible.png'))
        await page.screenshot(path=str(OUT/'usage-on-canvas.png'))
        rows = await page.get_by_test_id('usage-row').evaluate_all("""rows => rows.map(row => ({
            detail: row.querySelector('.ca-usage__detail').title,
            shown_amount: row.querySelector('.ca-usage__cost').textContent
        }))""")
        assert rows == [{'detail': row['detail'], 'shown_amount': f"-${row['amount_usd']:.2f}"} for row in usage['items']]
        ui.update({'http': usage, 'rows': rows, 'page': await page.get_by_test_id('usage-page').inner_text(), 'fixture_balance_only': True})
        return shapes

    monkeypatch.setattr(archived, 'make_stubs', loopback_with_wallet)
    monkeypatch.setattr(archived, 'save_canvas', inspect_canvas_and_usage)
    await archived.test_archived_one_start(real_host, ws_forward, monkeypatch)
    receipt = json.loads((OUT/'native-package-evidence.json').read_text())
    assert receipt['pins'] == PINS
    assert receipt['confirmed_once'] and len(receipt['quotes']) == 1
    assert receipt['provider_posts'] == {'still': 1, 'motion': 1, 'upload': 1, 'external': 0}
    assert receipt['external_spend_usd'] == 0 and receipt['llm_cost_usd'] == 0
    assert receipt['original_provenance']['still']['sha256'] == STILL_SOURCE_SHA
    assert receipt['originals']['still']['provider_sha256'] == STILL_SOURCE_SHA
    assert receipt['originals']['still']['placed_sha256'] == STILL_DELIVERED_SHA
    assert receipt['source_uploads'] == [STILL_DELIVERED_SHA]
    assert receipt['original_provenance']['motion']['sha256'] == VIDEO_SHA
    assert receipt['originals']['motion']['placed_sha256'] == VIDEO_SHA
    usages = receipt['local_usage']
    actual = settled(usages)
    assert actual == settled(ui['http'])
    assert ui['page'].strip() == '1 / 1'
    assert usages['total'] == len(actual) and ui['http']['total'] == len(ui['rows'])
    media_rows = {tool: (detail, amount) for tool,detail,amount in actual if tool in SUPPLIER_ROWS}
    assert media_rows == SUPPLIER_ROWS
    logical = [(tool, amount) for tool,_,amount in actual if tool in LOGICAL_ROWS]
    total = sum((amount for _,_,amount in actual), Decimal(0))
    save('whole-usage-receipt.json', {
        'pins': PINS, 'native_fixture': 'Archived DeepSeek tool choices and WaveSpeed PNG/MP4 via independent loopback servers',
        'actual_external_spend_usd': 0, 'provider_generation_posts': receipt['provider_posts'],
        'archive_still_input_sha256': STILL_SOURCE_SHA, 'native_still_delivery_source_sha256': STILL_DELIVERED_SHA,
        'archive_motion_and_native_delivery_sha256': VIDEO_SHA,
        'actual_total_rows': len(actual), 'accounting_checked_usd': str(total),
        'goal_total_rows': 2, 'goal_accounting_usd': '1.386',
        'native_acceptance_met': len(actual) == 2 and total == Decimal('1.386'),
        'strict_expected_rows_this_pin': EXPECT_USAGE_COUNT, 'http': usages, 'ui': ui,
    })
    assert len(actual) == EXPECT_USAGE_COUNT
    if EXPECT_USAGE_COUNT == 4:
        assert dict(logical) == LOGICAL_ROWS and total == Decimal('2.772')
    else:
        assert not logical and total == Decimal('1.386')


def test_original_and_receipt_mismatch(tmp_path):
    archived.test_lineage_rejects_upstream_file_and_wrong_receipt(tmp_path)
