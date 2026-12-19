import base64
import io
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import _view_canvas_key


@pytest.fixture
def preview(monkeypatch):
    with Image.new("RGBA", (3, 2), (0, 0, 0, 255)) as image:
        image.putpixel((0, 0), (12, 34, 56, 255))
        image.putpixel((2, 0), (171, 205, 239, 128))
        image.putpixel((1, 1), (255, 241, 222, 0))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
    png = base64.b64encode(buffer.getvalue()).decode("ascii")
    reply = {"png": png, "width": 3, "height": 2, "source_width": 30, "source_height": 20}
    submit = AsyncMock(return_value=reply)
    monkeypatch.setattr(canvas, "submit_command", submit)
    return submit, png


def test_view_canvas_advertises_optional_sample_points():
    schema = canvas.TOOLS["view_canvas"]["inputSchema"]
    assert "sample_points" not in schema["required"]
    points = schema["properties"]["sample_points"]
    assert (points["type"], points["minItems"], points["maxItems"]) == ("array", 1, 12)
    point = points["items"]
    assert point["type"] == "object"
    assert set(point["required"]) == {"x", "y"}
    assert set(point["properties"]) == {"x", "y"}
    assert point["additionalProperties"] is False
    for coordinate in point["properties"].values():
        assert (coordinate["type"], coordinate["minimum"]) == ("integer", 0)


async def test_view_canvas_samples_png_in_input_order_without_changing_image(preview):
    submit, png = preview
    options = {"ids": ["shape:artwork"], "max_px": 3}
    expected = [
        {"x": 1, "y": 1, "hex": None, "alpha": 0},
        {"x": 0, "y": 0, "hex": "#0C2238", "alpha": 255},
        {"x": 2, "y": 0, "hex": "#ABCDEF", "alpha": 128},
    ] * 4
    points = [{"x": sample["x"], "y": sample["y"]} for sample in expected]

    result = await canvas.TOOLS["view_canvas"]["handler"]({**options, "sample_points": points})

    submit.assert_awaited_once()
    assert submit.await_args.args[:2] == ("view_canvas", options)
    assert result["color_samples"] == expected
    assert result["_images"] == [{"data": png, "mime": "image/png"}]


async def test_view_canvas_without_sampling_returns_existing_preview(preview):
    submit, png = preview
    options = {"ids": ["shape:artwork"], "max_px": 3}

    result = await canvas.TOOLS["view_canvas"]["handler"](options)

    submit.assert_awaited_once()
    assert submit.await_args.args[:2] == ("view_canvas", options)
    assert result == {"width": 3, "height": 2, "source_width": 30, "source_height": 20,
                      "_images": [{"data": png, "mime": "image/png"}]}


@pytest.mark.parametrize("points", [
    None, {"x": 0, "y": 0}, [], [{"x": 0, "y": 0}] * 13,
    [None], [{"x": 0}], [{"x": 0, "y": 0, "z": 0}],
    [{"x": True, "y": 0}], [{"x": 0, "y": 1.0}], [{"x": "0", "y": 0}], [{"x": 0, "y": -1}],
])
async def test_view_canvas_rejects_malformed_sample_points_before_relay(preview, points):
    submit, _ = preview

    with pytest.raises(ValueError):
        await canvas.TOOLS["view_canvas"]["handler"]({"sample_points": points})

    submit.assert_not_awaited()


async def test_view_canvas_rejects_sampling_contact_sheets_before_relay(preview):
    submit, _ = preview

    with pytest.raises(ValueError):
        await canvas.TOOLS["view_canvas"]["handler"]({
            "contact_sheet": True, "ids": ["shape:first", "shape:second"],
            "sample_points": [{"x": 0, "y": 0}],
        })

    submit.assert_not_awaited()


@pytest.mark.parametrize("point", [{"x": 3, "y": 0}, {"x": 0, "y": 2}])
async def test_view_canvas_checks_bounds_against_returned_png(preview, point):
    submit, _ = preview

    with pytest.raises(ValueError):
        await canvas.TOOLS["view_canvas"]["handler"]({"sample_points": [{"x": 0, "y": 0}, point]})

    submit.assert_awaited_once()


def test_view_canvas_sampling_bypasses_view_cache():
    assert _view_canvas_key("view_canvas", {})
    assert _view_canvas_key("view_canvas", {"sample_points": [{"x": 0, "y": 0}]}) == ""


@pytest.mark.parametrize(("thumbnail_option", "requested_width", "thumbnail_size"), [
    ("thumbnail_width", 2, (2, 1)),
    ("thumbnail_max_width", 2, (1, 1)),
])
async def test_view_canvas_samples_overview_when_returning_thumbnail(
    preview, thumbnail_option, requested_width, thumbnail_size,
):
    submit, png = preview
    options = {"ids": ["shape:artwork"], "max_px": 3}
    points = [{"x": 2, "y": 0}, {"x": 0, "y": 0}]

    result = await canvas.TOOLS["view_canvas"]["handler"]({
        **options, thumbnail_option: requested_width, "sample_points": points,
    })

    submit.assert_called_once()
    submit.assert_awaited_once()
    assert submit.await_args.args[:2] == ("view_canvas", options)
    assert (result["width"], result["height"]) == (3, 2)
    assert result["image_order"] == ["thumbnail", "overview"]
    assert result["thumbnail"] == dict(zip(("width", "height"), thumbnail_size))
    thumbnail, overview = result["_images"]
    assert thumbnail["mime"] == "image/png"
    with Image.open(io.BytesIO(base64.b64decode(thumbnail["data"]))) as image:
        assert image.format == "PNG"
        assert image.size == thumbnail_size
    assert overview == {"data": png, "mime": "image/png"}
    assert result["color_samples"] == [
        {"x": 2, "y": 0, "hex": "#ABCDEF", "alpha": 128},
        {"x": 0, "y": 0, "hex": "#0C2238", "alpha": 255},
    ]


@pytest.mark.parametrize("invalid_options", [
    {"contact_sheet": True},
    {"crop": {"x": 0, "y": 0, "width": 1, "height": 1}},
    {"thumbnail_max_width": 1},
    {"sample_points": [{"x": True, "y": 0}]},
])
async def test_view_canvas_rejects_invalid_thumbnail_sampling_before_relay(preview, invalid_options):
    submit, _ = preview
    args = {
        "ids": ["shape:artwork"], "thumbnail_width": 1,
        "sample_points": [{"x": 0, "y": 0}],
    }

    with pytest.raises(ValueError):
        await canvas.TOOLS["view_canvas"]["handler"]({**args, **invalid_options})

    submit.assert_not_called()


@pytest.mark.parametrize("mode", ["batch", "serial", "after_edit"])
async def test_sampled_proof_and_reference_stay_visible_and_refresh(monkeypatch, mode):
    import json

    from ComfyArt.bot.local_llm import _tool_images
    from test_agent_budget_391 import Rig, calls, reply

    def png(size, color):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    reference = ("view_canvas", dict(skill_image=dict(id="atlas", path="swatch.png"),
                                     sample_points=[dict(x=1, y=1)]))
    pair = ("view_canvas", dict(ids=["shape:card"], thumbnail_width=64, max_px=256,
                                sample_points=[dict(x=200, y=20)]))

    pair_reads = 0

    def render(name, args, n):
        nonlocal pair_reads
        if name != "view_canvas":
            return "{}", []
        if args == reference[1]:
            return json.dumps(dict(width=80, height=40, skill_image=args["skill_image"])), [png((80, 40), "red")]
        pair_reads += 1
        color = "#006655" if pair_reads == 1 else "#CC8800"
        receipt = dict(width=256, height=128, thumbnail=dict(width=64, height=32),
                       image_order=["thumbnail", "overview"],
                       color_samples=[dict(x=200, y=20, hex=color, alpha=255)])
        return json.dumps(receipt), [png((64, 32), color), png((256, 128), color)]

    steps = [calls(pair), calls(reference)] if mode == "serial" else [calls(reference, pair)]
    if mode == "after_edit":
        steps = [calls(("update_shapes", {"updates": [{"id": "shape:type", "letter_spacing": 2}]}),
                       ("get_canvas", {}), reference, pair)]
    rig = Rig(monkeypatch, [*steps, calls(reference, pair), reply("ok")], mcp=render)
    result, _ = await rig.send("[Review: ON]\n\nCheck both sizes against the bundled palette.")
    assert not result.error
    for messages, color in zip(rig.requests[-2:], ["#006655", "#CC8800"]):
        assert color in next(m["content"] for m in reversed(messages)
                             if m["role"] == "tool" and "color_samples" in m["content"])
        sizes = []
        for part in _tool_images(messages):
            data = base64.b64decode(part["image_url"]["url"].split(",")[1])
            with Image.open(io.BytesIO(data)) as image:
                sizes.append(image.size)
        assert sorted(sizes) == [(80, 40), (256, 168)]
    assert sum(name == "view_canvas" for name, _ in rig.mcp) == 4


def test_review_packing_never_spans_writes_or_assumes_deferred_work_finished():
    from ComfyArt.bot.local_llm import _pack_after_edits

    ref = dict(name="view_canvas", args={"ids": ["shape:mark"]})
    proof = dict(name="view_canvas", args={"ids": ["shape:station"], "thumbnail_width": 64})
    edit = dict(name="update_shapes", args={})
    for batch in ([dict(name="edit_image", args={}), ref, proof], [edit, ref, edit, proof]):
        _pack_after_edits(batch, 2)
        assert "packed_key" not in proof
