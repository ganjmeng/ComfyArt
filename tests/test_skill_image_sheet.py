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


def _preview(width, height, color, **selector):
    buffer = io.BytesIO()
    with Image.new("RGB", (width, height), color) as image:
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
    pytest.param({"ids": ["shape:poster"], "tile_crops": [CROP]}, id="tile-crops"),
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
