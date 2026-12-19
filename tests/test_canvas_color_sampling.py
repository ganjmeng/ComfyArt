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
