import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from types import SimpleNamespace

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image
import pytest
import pytest_asyncio

from three_board_transport import PRICE, ThreeBoardFence
from released_three_board_transport import BALANCE, ReleasedThreeBoardFence


ROOT = Path(__file__).resolve().parent
FROZEN = json.loads((ROOT / "frozen-native-plan.json").read_bytes())
MODEL, TIER = FROZEN["model"], FROZEN["tier"]
POST = f"/api/v3/{MODEL}"


def frozen_steps():
    raw = (ROOT / "creator-corrected-plan.json").read_bytes()
    assert sha256(raw).hexdigest() == FROZEN["variant_sha256"]
    rows = json.loads(raw)["rows"]
    for row, digest in zip(rows, FROZEN["rows"], strict=True):
        assert sha256(row["arguments"]["prompt"].encode()).hexdigest() == row["prompt_sha256"] == digest["prompt_sha256"]
    return [{"tool": "generate_image", "text": row["role"], "arguments": {**row["arguments"], "model": MODEL}}
            for row in rows]


def render(color):
    stream = BytesIO()
    Image.new("RGB", (20, 12), color).save(stream, format="PNG")
    return stream.getvalue()


@pytest_asyncio.fixture
async def local_supplier(tmp_path, monkeypatch):
    steps = frozen_steps()
    calls, blocks = [], []
    original = {f"task{idx}": render(color) for idx, color in enumerate(("red", "green", "blue"), 1)}
    card = {"kind": "plan_quote", "status": "pending", "ask_id": "native-first", "price_state": "quote",
            "lines": [{"text": step["text"], "source": "quote"} for step in steps]}
    blocks.append(card)
    line = SimpleNamespace(source="quote", routed_model=MODEL, amount=0.09, units=1)
    priced = SimpleNamespace(total=0.27, ask=True, lines=[line] * 3)
    faults = {"submit": 200, "price": 0.09, "foreign_result": False}

    async def upstream(request):
        path = request.path
        if path == BALANCE:
            return web.json_response({"code": 200, "data": {"balance": 10}})
        if path == PRICE:
            calls.append("price")
            return web.json_response({"code": 200, "data": {"price": faults["price"]}})
        if path == POST:
            idx = 1 + calls.count("submit")
            calls.append("submit")
            assert (tmp_path / "attempts" / f"board-{idx:02}.json").is_file()
            return web.json_response({"code": 200, "data": {"id": f"task{idx}"}}, status=faults["submit"])
        if path.startswith("/api/v3/predictions/"):
            task = path.split("/")[-2]
            calls.append("result")
            url = "https://example.invalid/never-fetch.png" if faults["foreign_result"] else str(server.make_url(f"/cdn/{task}.png"))
            return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [url]}})
        if path.startswith("/cdn/"):
            calls.append("original")
            return web.Response(body=original[Path(path).stem], content_type="image/png")
        calls.append("unexpected")
        raise web.HTTPBadRequest()

    app = web.Application()
    app.router.add_route("*", "/{any:.*}", upstream)
    async with TestServer(app) as server:
        origin = str(server.make_url("/")).rstrip("/")
        ws = SimpleNamespace(_base=lambda: origin, _official_price_amount=lambda payload: payload["data"]["price"],
                             aiohttp=aiohttp)
        fence = ThreeBoardFence(tmp_path, pins=FROZEN["pins"], rows=FROZEN["rows"], expected_model=MODEL,
                                expected_inputs=TIER, native_blocks=lambda: blocks, supplier_origin=origin,
                                expected_unit_usd="0.09")
        fence.install(monkeypatch, ws)
        async with ws.aiohttp.ClientSession() as session:
            async def price():
                return await session.post(server.make_url(PRICE), json={"model_id": MODEL, "input": TIER})

            async def submit(index, **extra):
                return await session.post(server.make_url(POST), json={**TIER,
                                          "prompt": steps[index]["arguments"]["prompt"], **extra})

            async def arm():
                await price()
                fence.arm(card, steps, priced, 0.3)

            async def start():
                await arm()
                card.update(status="answered", selected=["start"])

            yield SimpleNamespace(session=session, steps=steps, priced=priced, card=card, price=price,
                                  submit=submit, arm=arm, start=start, fence=fence, calls=calls, original=original,
                                  faults=faults, blocks=blocks, server=server)


@pytest.mark.asyncio
async def test_frozen_plan_weighs_one_price_and_three_distinct_tasks(local_supplier, tmp_path):
    case = local_supplier
    await case.start()
    assert case.calls == ["price"] and case.fence.counts() == [1, 0, 0]
    for index, (step, (task, raw)) in enumerate(zip(case.steps, case.original.items(), strict=True)):
        await case.price()
        response = await case.submit(index)
        assert (await response.json())["data"]["id"] == task
        result = await case.session.get(case.server.make_url(f"/api/v3/predictions/{task}/result"))
        [location] = (await result.json())["data"]["outputs"]
        output = await case.session.get(location)
        assert await output.read() == raw
        assert case.fence.originals[step["text"]]["sha256"] == sha256(raw).hexdigest()
        assert (tmp_path / f"board-{index + 1:02}.png").read_bytes() == raw
    proof = case.fence.finish()
    assert proof["counts"] == [4, 3, 0] and proof["native_starts"] == proof["distinct_prestart_price_requests"] == 1
    assert proof["total_test_usd"] == "0.27" and proof["new_supplier_fees_usd"] == 0
    assert case.calls == ["price", *(["price", "submit", "result", "original"] * 3)]


@pytest.mark.asyncio
async def test_no_duplicate_price_or_media_without_matching_native_start(local_supplier, tmp_path):
    case = local_supplier
    await case.arm()
    with pytest.raises(AssertionError, match="matching native Start"):
        await case.price()
    for choice in ("cancel", "start"):
        case.card.update(status="answered", selected=[choice], ask_id="other-card")
        with pytest.raises(AssertionError, match="matching native Start"):
            await case.submit(0)
    assert case.calls == ["price"] and not list((tmp_path / "attempts").iterdir())


@pytest.mark.asyncio
async def test_checks_tier_refs_prompt_and_allows_no_external_address(local_supplier, tmp_path):
    case = local_supplier
    await case.start()
    await case.price()
    for changed in ({"images": ["/cdn/source.png"]}, {"aspect_ratio": "1:1"}, {"prompt": "changed"}):
        with pytest.raises(AssertionError):
            await case.submit(0, **changed)
    with pytest.raises(AssertionError, match="Unapproved synthetic supplier operation"):
        await case.session.post(case.server.make_url("/api/v3/media/upload/binary"))
    with pytest.raises(AssertionError, match="loopback origin"):
        await case.session.get("https://example.invalid/no-network")
    assert case.calls == ["price", "price"] and not list((tmp_path / "attempts").iterdir())


@pytest.mark.asyncio
async def test_refuses_changed_approval_prompt_and_price(local_supplier):
    case = local_supplier
    await case.price()
    case.steps[0]["arguments"]["prompt"] += " changed"
    with pytest.raises(AssertionError, match="not frozen"):
        case.fence.arm(case.card, case.steps, case.priced, 1)
    case.steps[0] = frozen_steps()[0]
    case.fence.arm(case.card, case.steps, case.priced, 1)
    case.card.update(status="answered", selected=["start"])
    case.faults["price"] = 0.10
    with pytest.raises(AssertionError):
        await case.price()
    assert not case.fence.submits and case.calls == ["price", "price"]


@pytest.mark.asyncio
async def test_submit_error_preserves_independent_row_marker_and_blocks_replay(local_supplier, tmp_path):
    case = local_supplier
    await case.start()
    await case.price()
    case.faults["submit"] = 503
    with pytest.raises(aiohttp.ClientResponseError):
        await case.submit(0)
    marker = tmp_path / "attempts" / "board-01.json"
    assert marker.is_file() and not case.fence.tasks
    assert json.loads(marker.read_bytes())["prompt_sha256"] == FROZEN["rows"][0]["prompt_sha256"]
    with pytest.raises(AssertionError):
        await case.submit(0)
    assert case.calls.count("submit") == 1


@pytest.mark.asyncio
async def test_only_task_returned_cdn_urls_can_be_read(local_supplier):
    case = local_supplier
    await case.start()
    with pytest.raises(AssertionError, match="Unapproved synthetic supplier operation"):
        await case.session.get(case.server.make_url("/cdn/task1.png"))
    await case.price()
    await case.submit(0)
    case.faults["foreign_result"] = True
    with pytest.raises(AssertionError, match="loopback origin"):
        await case.session.get(case.server.make_url("/api/v3/predictions/task1/result"))
    assert "original" not in case.calls and not case.fence.originals


@pytest.mark.asyncio
async def test_independent_release_must_match_current_quote_bytes(local_supplier, tmp_path, monkeypatch):
    case = local_supplier
    original = ROOT.parent / "quote-official-b0d" / "evidence.json"
    raw = original.read_bytes()
    local_receipt = tmp_path / "verified-quote.json"
    local_receipt.write_bytes(raw)
    out = tmp_path / "released"
    out.mkdir()
    options = {"frozen": FROZEN, "native_blocks": lambda: case.blocks,
               "supplier_origin": str(case.server.make_url("/")).rstrip("/"), "attempt_dir": out / "attempts",
               "official_receipt": local_receipt, "official_sha256": sha256(raw).hexdigest()}
    with pytest.raises(AssertionError, match="another prompt plan"):
        ReleasedThreeBoardFence(out, **options)
    synthetic = json.loads(raw)
    synthetic.update(synthetic_fixture=True, corrected_plan_sha256=FROZEN["variant_sha256"],
                     prompt_sha256=[row["prompt_sha256"] for row in FROZEN["rows"]])
    raw = json.dumps(synthetic).encode()
    local_receipt.write_bytes(raw)
    options["official_sha256"] = sha256(raw).hexdigest()
    monkeypatch.setenv("YEBAI_RUN_LIVE", "yes")
    with pytest.raises(AssertionError, match="mock quote"):
        ReleasedThreeBoardFence(out, **options, live=True)
    os.utime(local_receipt, (1, 1))
    with pytest.raises(AssertionError, match="stale"):
        ReleasedThreeBoardFence(out, **options)
    local_receipt.write_bytes(raw)
    fence = ReleasedThreeBoardFence(out, **options)

    async def dummy_download(*_args):
        raise AssertionError("No picture can be downloaded in this authorization case")

    ws = SimpleNamespace(_base=lambda: fence.origin, _official_price_amount=lambda body: body["data"]["price"],
                         aiohttp=aiohttp, _download=dummy_download)
    fence.install(monkeypatch, ws)
    async with fence.ClientSession() as session:
        await session.post(case.server.make_url(PRICE), json={"model_id": MODEL, "input": TIER})
        release = asyncio.create_task(fence.authorize_release(case.card, case.steps, case.priced, timeout=5))
        try:
            for _ in range(40):
                if (out / "review-ready.json").exists():
                    break
                await asyncio.sleep(0.025)
            challenge = json.loads((out / "review-ready.json").read_bytes())
            assert challenge["pins"] == FROZEN["pins"] and challenge["total_usd"] == "0.27"
            assert challenge["corrected_plan_sha256"] == FROZEN["variant_sha256"]
            assert challenge["canceled_official_receipt_sha256"] == options["official_sha256"]
            assert challenge["ask_id"] == case.card["ask_id"] and len(challenge["prompt_sha256"]) == 3
            case.card.update(status="answered", selected=["start"])
            with pytest.raises(AssertionError, match="not independently released"):
                await session.post(case.server.make_url(POST), json={**TIER, "prompt": case.steps[0]["arguments"]["prompt"]})
            (out / "release.json").write_text(json.dumps({**challenge, "ask_id": "wrong-ask"}))
            with pytest.raises(AssertionError, match="byte for byte"):
                await release
            assert case.calls == ["price"] and not list((out / "attempts").iterdir())
        finally:
            if not release.done():
                release.cancel()
                await asyncio.gather(release, return_exceptions=True)
