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
    assert _retained_views([((pair,), {}), ((pair,), {})]) == {pair}
    assert _retained_views([((pair,), {}), ((other,), {})]) == {other}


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


@pytest.mark.parametrize("same_batch", [False, True])
async def test_revisit_pair_after_review_crops(monkeypatch, same_batch):
    """One crop can evict the thumbnail, including before the batch is packed."""
    from test_agent_budget_391 import Rig, calls, reply
    from ComfyArt.bot.local_llm import _tool_images

    ids = ["shape:poster"]
    pair = ("view_canvas", dict(ids=ids, thumbnail_width=96, max_px=320))
    left, right = [
        ("view_canvas", dict(ids=ids, crop=dict(x=x, y=0, width=160, height=64, preview_width=w)))
        for x, w in [(0, 80), (160, 160)]
    ]

    def png(size, color):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def render(name, args, n):
        data = dict(id=ids[0], source_width=320, source_height=180)
        if "crop" in args:
            rect = args["crop"].copy()
            width = rect.pop("preview_width")
            data.update(crop=rect, width=width, height=width * 2 // 5)
            images = [png((width, data["height"]), "red" if rect["x"] else "blue")]
        else:
            data.update(width=320, height=180, thumbnail=dict(width=96, height=54))
            images = [png((96, 54), "gray"), png((320, 180), "gray")]
        return json.dumps(data), images

    steps = [calls(left, pair)] if same_batch else [calls(left, right), calls(pair)]
    rig = Rig(monkeypatch, [calls(pair), *steps, reply("done")], mcp=render)
    result, _ = await rig.send("[Review: ON]\n\nInspect the poster at both sizes and check the texture.")
    assert not result.error
    assert rig.mcp == [pair, left, *([] if same_batch else [right]), pair]
    first = list(_tool_images(rig.requests[1]))
    assert len(first) == 2 and list(_tool_images(rig.requests[-1])) == first
    if not same_batch:
        overview, sheet = _tool_images(rig.requests[2])
        assert overview == first[1]
        with Image.open(io.BytesIO(base64.b64decode(sheet["image_url"]["url"].split(",")[1]))) as im:
            assert im.size == (160, 32 + 8 + 64)  # Two actual sizes with the sheet gutter.
            assert im.getpixel((40, 16))[2] > 230 and im.getpixel((80, 72))[0] > 230


def test_wait_suggests_pair_for_one_large_raster_only(monkeypatch):
    from ComfyArt.bot import local_llm

    row = dict(status="done", id="shape:job", placed=True, generation_succeeded=True,
               delivered=1, shapes=["shape:room"], delivered_size=dict(width=2720, height=1530))

    def receipt(*rows, lang="en", **options):
        raw = json.dumps(dict(status="done", results=list(rows)))
        text = local_llm._append_wait_refs_hint(raw, lang, review=True, **options)
        result = json.loads(text)
        assert result["results"] == list(rows)
        return result

    standard = {"ids": ["shape:room"]}
    pair = receipt(row, lang="zh")
    assert pair["review_next"] == {"name": "view_canvas", "arguments": dict(
        standard, thumbnail_width=384, max_px=1280)}
    assert "review_more" not in pair
    portrait = receipt(dict(row, delivered_size=dict(width=1080, height=1920)))
    assert portrait["review_next"]["arguments"]["thumbnail_width"] == 360
    for changes in (dict(delivered_size=dict(width=800, height=600)),
                    dict(delivered_size=dict(width=300, height=2000)), dict(delivered=2)):
        assert receipt(dict(row, **changes))["review_next"]["arguments"] == standard
    compared = receipt(row, review_inputs={"shape:job": (["shape:base"], ["base"])})
    assert compared["review_compare"]["arguments"]["ids"] == ["shape:base", "shape:room"]
    assert compared["review_next"]["arguments"] == standard

    # Extra guidance must never displace a valid delivery receipt or its original action.
    monkeypatch.setattr(local_llm, "TOOL_RESULT_CAP", len(json.dumps(pair, ensure_ascii=False)) - 1)
    assert receipt(row, lang="zh")["review_next"]["arguments"] == standard
