import base64
import io
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import _view_canvas_key


REFS = [{"id": "print-kit", "path": f"Proofs/Print Proof {i}.png"} for i in range(6, 0, -1)]
COLORS = ["red", "lime", "blue", "cyan", "magenta", "yellow"]
CROP = {"x": 0, "y": 0, "width": 2, "height": 2}


def _preview(width, height, color, *, corner=None, **selector):
    buffer = io.BytesIO()
    with Image.new("RGB", (width, height), color) as image:
        if corner is not None:
            image.putpixel((width - 1, height - 1), corner)
        image.save(buffer, "PNG")
        pixel = image.getpixel((0, 0))
    return {
        **selector,
        "width": width, "height": height, "source_width": width, "source_height": height,
        "png": base64.b64encode(buffer.getvalue()).decode("ascii"),
    }, pixel


def test_skill_image_sheet_is_advertised():
    schema = canvas.TOOLS["view_canvas"]["inputSchema"]
    images = schema["properties"]["skill_images"]
    assert "skill_images" not in schema["required"]
    assert (images["type"], images["minItems"], images["maxItems"]) == ("array", 1, 6)
    assert set(images["items"]["required"]) == {"id", "path"}


@pytest.mark.parametrize("count, ids", [
    pytest.param(6, None, id="six-skill-images"),
    pytest.param(2, ["loose:4", "shape:poster"], id="mixed"),
    pytest.param(1, ["shape:poster"], id="two-total"),
])
async def test_skill_image_sheet_renders_whole_tiles_in_order(monkeypatch, count, ids):
    refs = REFS[:count]
    request = {"contact_sheet": True, "skill_images": refs, "max_px": 128}
    if ids is not None:
        request["ids"] = ids
    selectors = [{"skill_image": ref} for ref in refs] + [{"id": sid} for sid in ids or []]
    previews = [_preview(8 + i, 6, COLORS[i], **selector) for i, selector in enumerate(selectors)]
    submit = AsyncMock(side_effect=[reply for reply, _ in previews])
    monkeypatch.setattr(canvas, "submit_command", submit)
    upload = "/api/view?filename=upload.png&type=input"
    resolve = Mock(return_value={"loose:4": upload})
    monkeypatch.setattr(canvas, "_chat_images", resolve)

    result = await canvas._relay("view_canvas")(request)

    expected_options = [{"skill_image": ref} for ref in refs]
    expected_options.extend({"ids": [sid]} for sid in ids or [])
    if ids and "loose:4" in ids:
        resolve.assert_called_once_with(["loose:4"])
        expected_options[count + ids.index("loose:4")]["_attached_image"] = upload
    else:
        resolve.assert_not_called()
    assert submit.await_count == len(expected_options)
    for call, expected in zip(submit.await_args_list, expected_options):
        action, options = call.args[:2]
        assert action == "view_canvas"
        assert 0 < options["max_px"] <= 128
        assert {key: value for key, value in options.items() if key != "max_px"} == expected

    block, = result["_images"]
    assert block["mime"] == "image/png"
    assert len(result["tiles"]) == len(selectors)
    with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image:
        assert image.size == (result["width"], result["height"])
        assert max(image.size) <= 128
        positions = []
        for tile, selector, (reply, pixel) in zip(result["tiles"], selectors, previews):
            assert {key: tile[key] for key in ("skill_image", "id") if key in tile} == selector
            keys = ("width", "height", "source_width", "source_height")
            assert [tile[key] for key in keys] == [reply[key] for key in keys]
            assert image.getpixel((tile["x"], tile["y"])) == pixel
            positions.append((tile["y"], tile["x"]))
        assert positions == sorted(positions)


@pytest.mark.parametrize("tile_width, sizes", [
    pytest.param(None, [(12, 8), (12, 18), (16, 12), (8, 8)], id="native-crops"),
    pytest.param(8, [(8, 5), (8, 12), (8, 6), (8, 8)], id="equal-width-crops"),
])
async def test_mixed_skill_image_sheet_renders_crops_in_selector_order(monkeypatch, tile_width, sizes):
    refs = [REFS[0], REFS[0]]
    ids = ["loose:4", "shape:poster"]
    crops = [dict(x=3, y=5, width=12, height=8), dict(x=19, y=7, width=12, height=18),
             dict(x=8, y=15, width=16, height=12), dict(x=14, y=24, width=8, height=8)]
    selectors = [{"skill_image": ref} for ref in refs] + [{"id": sid} for sid in ids]
    corners = [(32, 64, 96), (64, 96, 128), (96, 128, 160), (128, 160, 192)]
    receipts = [_preview(*size, color, corner=corner, crop=crop, **selector)
                for size, color, corner, crop, selector in zip(sizes, COLORS, corners, crops, selectors)]
    for receipt, _ in receipts:
        receipt.update(source_width=48, source_height=40)
    submit = AsyncMock(side_effect=[receipt for receipt, _ in receipts])
    monkeypatch.setattr(canvas, "submit_command", submit)
    upload = "/api/view?filename=upload.png&type=input"
    resolve = Mock(return_value={ids[0]: upload})
    monkeypatch.setattr(canvas, "_chat_images", resolve)
    request = dict(contact_sheet=True, skill_images=refs, ids=ids, tile_crops=crops, max_px=128)
    if tile_width is not None:
        request["tile_width"] = tile_width

    result = await canvas._relay("view_canvas")(request)

    resolve.assert_called_once_with([ids[0]])
    calls = [call.args[:2] for call in submit.await_args_list]
    assert [action for action, _ in calls] == ["view_canvas"] * len(selectors)
    expected = selectors[:2] + [{"ids": ids[:1], "_attached_image": upload}, {"ids": ids[1:]}]
    assert [{k: v for k, v in options.items() if k != "max_px"} for _, options in calls] == [
        dict(selector, crop=crop) for selector, crop in zip(expected, crops)
    ]
    if tile_width is not None:
        assert [options["max_px"] for _, options in calls] == [max(size) for size in sizes]

    block, = result["_images"]
    tiles = result["tiles"]
    assert len(tiles) == len(selectors)
    assert tiles[0]["x"] < tiles[1]["x"] and tiles[2]["x"] < tiles[3]["x"]
    assert max(tile["y"] + tile["height"] for tile in tiles[:2]) < min(tile["y"] for tile in tiles[2:])
    with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image:
        assert image.size == (result["width"], result["height"])
        assert max(image.size) <= request["max_px"]
        for tile, selector, crop, size, (_, pixel), corner in zip(tiles, selectors, crops, sizes, receipts, corners):
            assert {key: tile[key] for key in ("skill_image", "id") if key in tile} == selector
            assert tile["crop"] == crop
            assert (tile["source_width"], tile["source_height"]) == (48, 40)
            assert (tile["width"], tile["height"]) == size
            x, y = tile["x"], tile["y"]
            assert image.getpixel((x, y)) == pixel
            assert image.getpixel((x + size[0] - 1, y + size[1] - 1)) == corner


@pytest.mark.parametrize("changes", [
    pytest.param({"contact_sheet": False, "ids": ["shape:poster"]}, id="without-contact-sheet"),
    pytest.param({"skill_images": []}, id="empty"),
    pytest.param({"skill_images": REFS[:1]}, id="one-total"),
    pytest.param({"skill_images": REFS, "ids": ["shape:poster"]}, id="seven-total"),
    pytest.param({"skill_images": [REFS[0], REFS[0]]}, id="duplicate-skill-selector"),
    pytest.param({"ids": ["shape:poster", "shape:poster"]}, id="duplicate-shape"),
    pytest.param({"ids": ["poster"]}, id="unqualified-shape"),
    pytest.param({"skill_image": REFS[0]}, id="singular-skill-selector"),
    pytest.param({"crop": CROP}, id="crop"),
    pytest.param({"ids": ["shape:poster"], "tile_crops": [CROP]}, id="missing-tile-crops"),
    pytest.param({"skill_images": [REFS[0], REFS[0]], "tile_crops": [CROP, CROP]}, id="duplicate-skill-crop"),
    pytest.param({"ids": ["shape:poster"] * 2, "tile_crops": [CROP] * 4}, id="duplicate-shape-crop"),
    pytest.param({"tile_width": 2}, id="tile-width-without-crops"),
    pytest.param({"sample_points": [{"x": 0, "y": 0}]}, id="sample-points"),
    *[
        pytest.param({"skill_images": [REFS[0], {**REFS[1], "path": path}]}, id=label)
        for label, path in [
            ("preview-url", "/api/view?filename=proof.png"),
            ("remote-url", "https://example.test/proof.png"),
            ("absolute-path", "/proof.png"),
            ("parent-path", "../proof.png"),
        ]
    ],
])
async def test_invalid_skill_image_sheet_never_submits_previews(monkeypatch, changes):
    submit = AsyncMock()
    monkeypatch.setattr(canvas, "submit_command", submit)
    request = {"contact_sheet": True, "skill_images": REFS[:2], **changes}

    with pytest.raises(ValueError):
        await canvas._relay("view_canvas")(request)

    submit.assert_not_awaited()


@pytest.mark.parametrize("changes", [
    pytest.param(None, id="legacy-preview"),
    pytest.param({"skill_image": REFS[0]}, id="wrong-selector"),
    pytest.param({"source_height": True}, id="unverified-source-size"),
    pytest.param({"width": 9, "source_width": 9}, id="wrong-png-size"),
    pytest.param({"crop": CROP}, id="cropped-preview"),
    pytest.param({"png": ""}, id="missing-png"),
])
async def test_bad_skill_image_receipt_rejects_the_entire_sheet(monkeypatch, changes):
    good, _ = _preview(8, 6, "red", skill_image=REFS[0])
    bad, _ = _preview(8, 6, "blue", skill_image=REFS[1])
    if changes is None:
        del bad["skill_image"]
    else:
        bad.update(changes)
    submit = AsyncMock(side_effect=[good, bad])
    monkeypatch.setattr(canvas, "submit_command", submit)

    with pytest.raises(ValueError):
        await canvas._relay("view_canvas")({"contact_sheet": True, "skill_images": REFS[:2]})

    assert submit.await_count == 2


async def test_wrong_skill_image_crop_receipt_rejects_the_entire_sheet(monkeypatch):
    first, _ = _preview(2, 2, "red", skill_image=REFS[0], crop=CROP)
    second_crop = {**CROP, "x": 3, "y": 4}
    second, _ = _preview(2, 2, "blue", skill_image=REFS[1], crop={**second_crop, "x": 2})
    for receipt in (first, second):
        receipt.update(source_width=8, source_height=8)
    submit = AsyncMock(side_effect=[first, second])
    monkeypatch.setattr(canvas, "submit_command", submit)

    with pytest.raises(ValueError):
        await canvas._relay("view_canvas")({
            "contact_sheet": True, "skill_images": REFS[:2], "tile_crops": [CROP, second_crop], "tile_width": 2,
        })

    assert submit.await_count == 2


def test_skill_image_sheet_has_no_reusable_view_key():
    base = {"contact_sheet": True, "ids": ["shape:b", "shape:a"], "max_px": 128}
    assert _view_canvas_key("view_canvas", base)
    request = {**base, "skill_images": REFS[:2]}
    assert not _view_canvas_key("view_canvas", request)
    assert not _view_canvas_key("view_canvas", {"contact_sheet": True, "skill_images": REFS[:2]})


async def test_review_keeps_skill_sheet_and_both_scales_of_its_frame(monkeypatch):
    import json

    from ComfyArt.bot.local_llm import _tool_image_parts
    from test_agent_budget_391 import Rig, calls, reply

    frame = "shape:poster"
    comparison = ("view_canvas", dict(ids=[frame], contact_sheet=True, skill_images=REFS[:1], max_px=128))
    scales = ("view_canvas", dict(ids=[frame], thumbnail_width=32, max_px=96))
    reference, lime = _preview(24, 12, "lime", skill_image=REFS[0])
    tile, blue = _preview(60, 30, "blue", id=frame)
    overview, _ = _preview(96, 48, "blue", id=frame)

    async def submit(action, options, *args, **kwargs):
        if "skill_image" in options:
            return reference.copy()
        return (tile if options["max_px"] == 60 else overview).copy()

    async def tool(session, endpoint, name, arguments):
        payload = await canvas._relay(name)(arguments)
        images = [f"data:{image['mime']};base64,{image['data']}" for image in payload.pop("_images")]
        return json.dumps(payload), images

    rig = Rig(monkeypatch, [calls(comparison, scales), reply("done")])
    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(rig.p, "_mcp_call_tool", tool)
    result, _ = await rig.send("[Review: ON]\n\nCompare the skill reference with the frame at both sizes.")
    assert not result.error

    sheet, pair = [parts for message in rig.requests[1] if (parts := _tool_image_parts(message))]
    assert "tool_call_id=t0" in sheet[0]["text"]
    assert "First 1 tile from skill_images" in sheet[0]["text"]
    assert "24x12, 60x30" in sheet[0]["text"]
    assert "tool_call_id=t1" in pair[0]["text"]
    assert "thumbnail 32x16" in pair[0]["text"] and "overview 96x48" in pair[0]["text"]

    for parts, size, samples in [
        (sheet, (128, 64), [((32, 32), lime), ((96, 32), blue)]),
        (pair, (96, 72), [((16, 8), blue), ((16, 20), (48, 48, 48)), ((48, 48), blue)]),
    ]:
        _, image_part = parts
        encoded = image_part["image_url"]["url"].split(",", 1)[1]
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
            assert image.size == size
            for point, color in samples:
                assert image.getpixel(point) == pytest.approx(color, abs=4)


async def test_installed_detail_checks_source_and_returned_png(monkeypatch):
    rect = dict(x=10, y=12, width=8, height=12)
    request = dict(skill_image=REFS[0], crop=dict(rect, preview_width=4, contrast_against="#FFFFFF"))
    response, _ = _preview(4, 6, "black", skill_image=REFS[0], crop=rect)
    response.update(source_width=50, source_height=30)
    wrong_size, _ = _preview(4, 5, "black")
    submit = AsyncMock(side_effect=[
        response.copy(), dict(response, source_height=23), dict(response, png=wrong_size["png"]),
        dict(response, crop=None), dict(response, skill_image=REFS[1]),
    ])
    monkeypatch.setattr(canvas, "submit_command", submit)
    view = canvas._relay("view_canvas")
    result = await view(request)
    assert result["preview_paper"]["contrast_px"] == 24
    assert submit.await_args.args[1]["max_px"] == 6
    for _ in range(4):
        with pytest.raises(ValueError):
            await view(request)
