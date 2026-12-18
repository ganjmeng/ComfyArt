"""One overview and a width-specific small proof from the same canvas state."""
import base64
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from ComfyArt.api import mcp
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, _view_canvas_key
from ComfyArt.bot.providers import TurnHandle


@pytest.mark.parametrize(("size", "small"), [((1280, 720), (384, 216)), ((720, 1280), (384, 683))])
async def test_thumbnail_pair_survives_planner_encoding(monkeypatch, size, small):
    reads = []
    args = {"ids": ["shape:poster"], "max_px": 1280, "thumbnail_width": 384}
    png = io.BytesIO()
    im = Image.new("RGB", size, "navy")
    im.paste("white", (0, 0, size[0] // 2, size[1]))
    im.save(png, "PNG")

    async def render(action, options, *a, **kw):
        reads.append(options)
        return dict(width=size[0], height=size[1], source_width=2048, source_height=2048,
                    png=base64.b64encode(png.getvalue()).decode())

    async def tool(*a, json_body, **kw):
        name, arguments = json_body["params"]["name"], json_body["params"]["arguments"]
        content = mcp._payload_to_content(await canvas._relay(name)(arguments))
        return {"result": {"content": content}}

    async def emit(e):
        pass

    provider = LocalLlmProvider(base_url=lambda: "http://localhost")
    monkeypatch.setattr(canvas, "submit_command", render)
    monkeypatch.setattr(provider, "_request_auxiliary_json", tool)
    turn = SimpleNamespace(chat_id="test", user_text="", mcp_endpoint="")
    viewed = set()
    item = dict(name="view_canvas", args=args, id="proof", skill_key="", cached=False)

    async def inspect():
        return await provider._emit_mcp(
            item, session=None, turn=turn, emit=emit, handle=TurnHandle(), done=[], lang="en",
            skill_cache={}, llm_model="local", viewed_canvas=viewed,
        )

    result, followup = await inspect()
    metadata = json.loads(result["content"])
    assert metadata["source_width"] == 2048
    assert metadata["thumbnail"] == {"width": small[0], "height": small[1]}
    parts = followup["content"][1:]
    assert len(parts) == 2
    for part, expected in zip(parts, [small, size]):
        raw = base64.b64decode(part["image_url"]["url"].split(",")[1])
        with Image.open(io.BytesIO(raw)) as image:
            assert image.size == expected and image.format == "JPEG"
            assert image.getpixel((0, 0))[0] > 245 and image.getpixel((expected[0] - 1, 0))[0] < 10
    assert len(await inspect()) == 1
    assert reads == [{"ids": args["ids"], "max_px": 1280}]
    assert len({_view_canvas_key("view_canvas", a) for a in (args, reads[0], dict(args, thumbnail_width=360))}) == 3


async def test_thumbnail_pair_rejects_invalid_size_and_mixed_modes(monkeypatch):
    calls = []

    async def render(*args, **kw):
        calls.append(args)
        return {}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    for change in ({"ids": []}, {"crop": {}}, {"contact_sheet": True}, {"skill_image": {}},
                   {"thumbnail_width": True}, {"max_px": 2048}, {"thumbnail_width": 1024}):
        with pytest.raises(ValueError):
            await view({"ids": ["shape:poster"], "thumbnail_width": 320, **change})
    assert not calls


def test_one_retained_screenshot_cannot_satisfy_a_pair():
    from ComfyArt.bot.local_llm import _retained_views
    pair = _view_canvas_key("view_canvas", {"ids": ["shape:a"], "thumbnail_width": 384})
    other = _view_canvas_key("view_canvas", {"ids": ["shape:b"]})
    assert _retained_views([(pair, {}), (pair, {})]) == {pair}
    assert _retained_views([(pair, {}), (other, {})]) == {other}


async def test_pair_will_not_enlarge_a_narrow_render(monkeypatch):
    async def render(*a, **kw):
        png = io.BytesIO()
        Image.new("RGB", (240, 480)).save(png, "PNG")
        return dict(width=240, height=480, png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    with pytest.raises(ValueError, match="rendered width"):
        await canvas._relay("view_canvas")({"ids": ["shape:frame"], "thumbnail_width": 320})


async def test_thumbnail_pair_is_refetched_after_eviction_in_same_batch(monkeypatch):
    from test_agent_budget_391 import Rig, calls, reply

    pair = ("view_canvas", {"ids": ["shape:a"], "thumbnail_width": 320})
    other = ("view_canvas", {"ids": ["shape:b"]})

    def render(name, args, n):
        labels = ("small", "large") if "thumbnail_width" in args else ("single",)
        return "{}", [f"https://example.com/{n}-{label}" for label in labels]

    rig = Rig(monkeypatch, [calls(pair), calls(pair), calls(other, pair), reply("done")], mcp=render)
    result, _ = await rig.send("Review both sizes.")
    assert not result.error
    assert rig.mcp == [pair, other, pair]  # No second read while the pair was intact.
    for turn, capture in [(1, 1), (2, 1), (3, 3)]:
        images = [part["image_url"]["url"] for msg in rig.requests[turn]
                  if isinstance(msg["content"], list) for part in msg["content"] if part["type"] == "image_url"]
        assert images == render(*pair, capture)[1]
