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
                   {"thumbnail_width": True}, {"thumbnail_max_width": 100}, {"max_px": 2048}, {"thumbnail_width": 1024}):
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
    paired = dict(standard, thumbnail_max_width=384, max_px=1280)
    pair = receipt(row, lang="zh")
    assert pair["review_next"] == {"name": "view_canvas", "arguments": paired}
    assert "review_more" not in pair
    portrait = receipt(dict(row, delivered_size=dict(width=1080, height=1920)))
    assert portrait["review_next"]["arguments"]["thumbnail_max_width"] == 360
    for changes in (dict(delivered_size=dict(width=800, height=600)),
                    dict(delivered_size=dict(width=300, height=2000)), dict(delivered=2), dict(error="failed")):
        assert receipt(dict(row, **changes))["review_next"]["arguments"] == standard
    assert "review_next" not in receipt({k: v for k, v in row.items() if k != "delivered_size"})
    assert receipt(dict(row, delivered=2, shapes=["shape:room", "shape:other"]))["review_next"]["arguments"] == {
        "ids": ["shape:room", "shape:other"], "contact_sheet": True}

    with monkeypatch.context() as limited:
        limited.setattr(local_llm, "TOOL_RESULT_CAP", len(json.dumps(pair, ensure_ascii=False, separators=(",", ":"))) - 1)
        assert receipt(row, lang="zh")["review_next"]["arguments"] == standard

    inputs = {"shape:job": (["shape:base"], ["base"])}
    original = receipt(dict(row, delivered_size=dict(width=800, height=600)), review_inputs=inputs)
    original["results"] = [row]
    with monkeypatch.context() as limited:
        limited.setattr(local_llm, "TOOL_RESULT_CAP", len(json.dumps(original, ensure_ascii=False, separators=(",", ":"))))
        assert receipt(row, review_inputs=inputs) == original

    compared = receipt(row, review_inputs=inputs)
    assert compared["review_compare"] == {"name": "view_canvas", "arguments": {
        "ids": ["shape:base", "shape:room"], "contact_sheet": True}}
    assert compared["review_roles"] == ["base", "output"]
    assert compared["review_next"] == {"name": "view_canvas", "arguments": paired}


async def test_wait_pair_fits_actual_render_without_relaxing_exact_width(monkeypatch):
    from ComfyArt.bot.local_llm import _append_wait_refs_hint

    row = dict(status="done", id="shape:job", placed=True, generation_succeeded=True,
               delivered=1, shapes=["shape:wide"], delivered_size=dict(width=8192, height=1024))
    raw = json.dumps(dict(status="done", results=[row]))
    args = json.loads(_append_wait_refs_hint(raw, review=True))["review_next"]["arguments"]
    reads = []

    async def render(action, options, *a, **kw):
        reads.append(options)
        png = io.BytesIO()
        Image.new("RGB", size, "red").save(png, "PNG")
        return dict(width=size[0], height=size[1], png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    for size, expected in [((1280, 160), (384, 48)), ((240, 30), (120, 15)), ((1, 1), None)]:
        result = await view(args)
        assert result["image_order"] == (["thumbnail", "overview"] if expected else ["overview"])
        assert len(result["_images"]) == len(result["image_order"])
        if expected:
            assert result["thumbnail"] == dict(zip(("width", "height"), expected))
        else:
            assert "thumbnail" not in result
    assert reads == [dict(ids=["shape:wide"], max_px=1280)] * 3
    exact = dict(reads[0], thumbnail_width=384)
    assert len({_view_canvas_key("view_canvas", opts) for opts in (args, exact, reads[0])}) == 3
    with pytest.raises(ValueError, match="rendered width"):
        await view(exact)


@pytest.mark.parametrize("mode", ["crop", "tiles", "packed", "off"])
async def test_review_keeps_adjacent_colored_lines(monkeypatch, mode):
    from test_agent_budget_391 import Rig, calls, reply
    from ComfyArt.bot.local_llm import _tool_images

    # Equal luminance: chroma subsampling would merge these two columns into one color.
    buf = io.BytesIO()
    Image.frombytes("RGB", (32, 32), bytes([255, 0, 0, 0, 130, 0]) * 512).save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    rects = [dict(x=x, y=0, width=32, height=32) for x in (0, 32)]
    sid = "shape:detail"
    views = [("view_canvas", dict(ids=[sid], crop=rect)) for rect in rects]
    if mode == "tiles":
        views = [("view_canvas", dict(ids=[sid, sid], contact_sheet=True, tile_crops=rects))]
    elif mode != "packed":
        views = views[:1]

    def render(name, args, n):
        if mode == "tiles":
            tiles = [(sid, url.split(",")[1], {"crop": rect}) for rect in rects]
            sheet = canvas._compose_sheet(tiles, columns=2, side=36)
            encoded = sheet.pop("_images")[0]["data"]
            return json.dumps(sheet), ["data:image/png;base64," + encoded]
        data = dict(id=sid, source_width=64, source_height=32, width=32, height=32, crop=args.get("crop"))
        return json.dumps(data), [url]

    rig = Rig(monkeypatch, [calls(*views), reply("done")], mcp=render)
    prefix = "" if mode == "off" else "[Review: ON]\n\n"
    result, _ = await rig.send(prefix + "Inspect thin stripes.")
    assert not result.error
    (part,) = _tool_images(rig.requests[-1])
    with Image.open(io.BytesIO(base64.b64decode(part["image_url"]["url"].split(",")[1]))) as image:
        if mode == "off":
            from ComfyArt.bot.local_llm import planner_image_url
            assert part["image_url"]["url"] == planner_image_url(url)
            return
        assert image.getpixel((8, 8))[0] > 230
        assert image.getpixel((9, 8))[0] < 25


@pytest.mark.parametrize("mode", ["default", "crop", "packed", "serial", "tiles"])
async def test_transparent_review_crop_preserves_requested_paper(monkeypatch, mode):
    from test_agent_budget_391 import Rig, calls, reply
    from ComfyArt.bot.local_llm import _tool_images

    buf = io.BytesIO()
    proof = Image.new("RGBA", (32, 32), (17, 31, 47, 0))
    proof.paste((0, 0, 0, 128), (0, 0, 32, 8))
    proof.save(buf, "PNG")
    png = base64.b64encode(buf.getvalue()).decode()
    sid = "shape:transparent"
    rects = [dict(x=x, y=0, width=32, height=32) for x in (0, 32)]
    crops = [
        dict(rects[0], contrast_against="#203040"),
        dict(rects[1], contrast_against="#f0c080"),
    ]
    if mode == "tiles":
        views = [("view_canvas", dict(ids=[sid, sid], contact_sheet=True,
                                     tile_crops=[crops[0], rects[1]], max_px=128))]
    else:
        selected = rects[:1] if mode == "default" else crops[:1] if mode == "crop" else crops
        views = [("view_canvas", dict(ids=[sid], crop=crop)) for crop in selected]

    async def submit(action, options, *args, **kwargs):
        rect = {key: options["crop"][key] for key in rects[0]}
        return dict(id=sid, source_width=64, source_height=32, width=32, height=32,
                    crop=rect, png=png, contrast_margins_px=None)

    wire = []

    async def render(session, endpoint, name, arguments):
        payload = await canvas._relay(name)(arguments)
        images = payload.pop("_images")
        wire.extend(images)
        return json.dumps(payload), [f"data:{image['mime']};base64,{image['data']}" for image in images]

    steps = [calls(*views)]
    if mode == "serial":
        steps = [calls(view) for view in views]
        steps[1]["choices"][0]["message"]["tool_calls"][0]["id"] = "call-second-crop"
    rig = Rig(monkeypatch, [*steps, reply("done")])
    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(rig.p, "_mcp_call_tool", render)

    result, _ = await rig.send("[Review: ON]\n\nInspect the transparent proof.")
    assert not result.error
    gray = (229, 229, 229)
    dark = (32, 48, 64)
    if mode == "tiles":
        (block,) = wire
        with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as sheet:
            assert sheet.format == "PNG" and sheet.size == (72, 36)
            assert [sheet.getpixel(point) for point in [(16, 16), (52, 16), (36, 16)]] == [dark, gray, gray]
            assert sheet.getpixel((16, 6)) == (16, 24, 32)
        samples = [((16, 16), dark), ((52, 16), gray)]
    else:
        assert wire == [{"mime": "image/png", "data": png}] * len(views)
        paper = gray if mode == "default" else dark
        samples = [((16, 16), paper), ((16, 4), tuple(channel // 2 for channel in paper))]
        if mode in ("packed", "serial"):
            samples.extend([((16, 56), (240, 192, 128)), ((16, 44), (120, 96, 64))])

    (part,) = _tool_images(rig.requests[-1])
    with Image.open(io.BytesIO(base64.b64decode(part["image_url"]["url"].split(",")[1]))) as image:
        assert image.format == "JPEG"
        for point, expected in samples:
            assert image.getpixel(point) == pytest.approx(expected, abs=3)


@pytest.mark.parametrize("case", ["fit", "oversize", "wrong_thumbnail", "serial", "serial_oversize"])
async def test_review_keeps_both_thumbnail_pairs(monkeypatch, case):
    from PIL import ImageChops
    from ComfyArt.bot.local_llm import _tool_image_parts, _tool_images, planner_image_url
    from test_agent_budget_391 import Rig, calls, reply

    views = [
        ("view_canvas", dict(ids=["shape:a"], thumbnail_width=96, max_px=320)),
        ("view_canvas", dict(ids=["shape:b"], thumbnail_max_width=120, max_px=400)),
    ]
    designs = [
        ((96, 48), (320, 160), ((255, 0, 0), (0, 0, 255))),
        ((120, 72), (400, 240), ((0, 255, 0), (255, 255, 0))),
    ]

    if case in ("oversize", "serial_oversize"):
        views[1][1].update(thumbnail_max_width=384, max_px=1280)
        designs[1] = ((384, 384), (1280, 1280), designs[1][2])

    def png(size, color):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def render(name, args, n):
        small, large, colors = designs[0 if args["ids"] == ["shape:a"] else 1]
        images = [png(size, color) for size, color in zip((small, large), colors)]
        data = dict(id=args["ids"][0], width=large[0], height=large[1],
                    thumbnail=dict(width=small[0], height=small[1]),
                    image_order=["thumbnail", "overview"])
        if case == "wrong_thumbnail" and args == views[1][1]:
            data["thumbnail"]["width"] += 1
        return json.dumps(data), images

    serial = case.startswith("serial")
    steps = [calls(view) for view in views] if serial else [calls(*views)]
    if serial:
        steps[1]["choices"][0]["message"]["tool_calls"][0]["id"] = "t1"
    initial_calls = [call for step in steps for call in step["choices"][0]["message"]["tool_calls"]]
    revisit = calls(*views)
    for i, call in enumerate(revisit["choices"][0]["message"]["tool_calls"]):
        call["id"] = f"revisit-{i}"
    rig = Rig(monkeypatch, [*steps, revisit, reply("done")], mcp=render)
    result, events = await rig.send("[Review: ON]\n\nInspect both designs at both sizes.")
    assert not result.error
    assert rig.mcp[:2] == views

    combined = rig.requests[-2]
    if serial:
        # A sent request must stay intact. If the next design cannot fit, keep
        # its raw pair and let the later batch fetch both designs afresh.
        def check_raw(request, index):
            (parts,) = [parts for msg in request if (parts := _tool_image_parts(msg))
                        and any(p.get("type") == "image_url" for p in parts)]
            assert f"tool_call_id=t{index}" in parts[0]["text"]
            assert "First thumbnail, then overview." in parts[0]["text"]
            small, large, colors = designs[index]
            assert [part["image_url"]["url"] for part in parts[1:]] == [
                planner_image_url(png(size, color)) for size, color in zip((small, large), colors)
            ]

        check_raw(rig.requests[1], 0)
        if case == "serial_oversize":
            check_raw(combined, 1)
            assert rig.mcp == views * 2
            return

    screenshots = [
        (msg["content"][0]["text"], part["image_url"]["url"])
        for msg in combined if isinstance(msg["content"], list)
        for part in msg["content"] if part["type"] == "image_url"
    ]
    assert len(screenshots) == 2
    for index, (call, (small, large, colors)) in enumerate(zip(initial_calls, designs)):
        attached = [item for item in screenshots if f"tool_call_id={call['id']}" in item[0]]
        assert len(attached) == 1, f"Expected one image for {call['id']}"
        (caption, url), = attached
        caption = caption.lower().replace("×", "x")
        assert views[index][1]["ids"][0] in caption
        assert "thumbnail" in caption and "overview" in caption
        assert f"{large[0]}x{large[1]}" in caption
        fallback = index == 1 and case in ("oversize", "wrong_thumbnail")
        (receipt,) = [json.loads(msg["content"]) for msg in combined
                      if msg["role"] == "tool" and msg["tool_call_id"] == call["id"]]
        (raw,) = [json.loads(event.text) for event in events if event.t == "tool_result" and event.id == call["id"]]
        assert raw["image_order"] == ["thumbnail", "overview"] and "thumbnail" in raw
        assert (receipt["width"], receipt["height"]) == large
        if fallback:
            assert "unverified" in caption
            assert receipt["image_order"] == ["overview"] and "thumbnail" not in receipt
        else:
            assert receipt["image_order"] == ["thumbnail", "overview"]
            assert receipt["thumbnail"] == dict(width=small[0], height=small[1])
            assert f"{small[0]}x{small[1]}" in caption
        with Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))) as image:
            assert image.format == "JPEG" and max(image.size) <= 1568
            for (width, height), color in zip((small, large), colors):
                diff = ImageChops.difference(image, Image.new("RGB", image.size, color))
                red, green, blue = (band.point(lambda value: 255 if value <= 12 else 0)
                                    for band in diff.split())
                box = ImageChops.multiply(ImageChops.multiply(red, green), blue).getbbox()
                if fallback and color == colors[0]:
                    assert box is None
                else:
                    assert box is not None
                    left, top, right, bottom = box
                    assert (right - left, bottom - top) == (width, height)

    assert rig.mcp == (views if case in ("fit", "serial") else [*views, views[1]])
    assert sorted(part["image_url"]["url"] for part in _tool_images(rig.requests[-1])) == sorted(
        url for _, url in screenshots
    )


@pytest.mark.parametrize("serial", [False, True], ids=["batch", "serial"])
@pytest.mark.parametrize("reference_first", [True, False])
@pytest.mark.parametrize("reference_args", [
    {"skill_image": {"id": "poster", "path": "reference.png"}},
    pytest.param(dict(skill_image={"id": "poster", "path": "reference.png"},
                      crop=dict(x=12, y=16, width=80, height=40)), id="installed_detail"),
    {"ids": ["loose:1"]},
    *[dict(ids=[target], crop=dict(x=12, y=16, width=80, height=40))
      for target in ("shape:poster", "loose:1")],
    pytest.param(dict(ids=["loose:1", "shape:poster"], contact_sheet=True, tile_crops=[
        dict(x=12, y=16, width=80, height=40), dict(x=24, y=8, width=72, height=36),
    ]), id="mixed-crop-sheet"),
])
async def test_review_keeps_thumbnail_pair_and_reference(monkeypatch, reference_first, reference_args, serial):
    from ComfyArt.bot.local_llm import _tool_image_parts, _tool_images, planner_image_url
    from test_agent_budget_391 import Rig, calls, reply

    reference = ("view_canvas", reference_args)
    pair = ("view_canvas", dict(ids=["shape:poster"], thumbnail_width=96, max_px=320))
    views = [reference, pair] if reference_first else [pair, reference]
    reference_receipt = dict(reference[1], width=80, height=40)
    is_crop = "crop" in reference_args
    is_sheet = "tile_crops" in reference_args
    reference_size = (168, 44) if is_sheet else (80, 40)
    sheet_caption = "Sheet tiles in request order (render px): 80x40, 72x36."
    if is_crop:
        if "ids" in reference_args:
            reference_receipt["id"] = reference_receipt.pop("ids")[0]
        reference_receipt.update(source_width=640, source_height=320)
    pair_receipt = dict(id="shape:poster", width=320, height=160, thumbnail=dict(width=96, height=48),
                        image_order=["thumbnail", "overview"])

    def png(size, color):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    if is_sheet:
        tiles = [
            (sid, png((crop["width"], crop["height"]), color).split(",")[1],
             dict(crop=crop, source_width=640, source_height=320, **canvas.crop_measurements(640, 320, **crop)))
            for sid, crop, color in zip(reference_args["ids"], reference_args["tile_crops"], ["lime", "purple"])
        ]
        reference_receipt = canvas._compose_sheet(tiles, columns=2, side=84, compact=True)
        reference_png = "data:image/png;base64," + reference_receipt.pop("_images")[0]["data"]
    else:
        reference_png = png(reference_size, "lime")

    def render(name, args, n):
        if args == reference_args:
            return json.dumps(reference_receipt), [reference_png if n <= 2 else png(reference_size, "yellow")]
        return json.dumps(pair_receipt), [png((96, 48), "red"), png((320, 160), "blue")]

    steps = [calls(view) for view in views] if serial else [calls(*views)]
    if serial:
        steps[1]["choices"][0]["message"]["tool_calls"][0]["id"] = "t1"
    revisit = calls(*views)
    for index, call in enumerate(revisit["choices"][0]["message"]["tool_calls"]):
        call["id"] = f"revisit-{index}"
    rig = Rig(monkeypatch, [*steps, revisit, reply("done")], mcp=render)
    result, _ = await rig.send("[Review: ON]\n\nCompare the reference with both sizes of the poster.")
    assert not result.error
    assert rig.mcp[:2] == views

    if serial:
        (parts,) = [parts for msg in rig.requests[1] if (parts := _tool_image_parts(msg))]
        assert "tool_call_id=t0" in parts[0]["text"]
        if reference_first:
            expected_images = [reference_png]
            if is_sheet:
                assert sheet_caption in parts[0]["text"]
        else:
            assert "First thumbnail, then overview." in parts[0]["text"]
            expected_images = [png((96, 48), "red"), png((320, 160), "blue")]
        assert [part["image_url"]["url"] for part in parts[1:]] == [
            planner_image_url(url, review_detail=(is_crop or is_sheet) and reference_first) for url in expected_images
        ]

    combined = rig.requests[-2]
    receipts = {msg["tool_call_id"]: json.loads(msg["content"]) for msg in combined if msg["role"] == "tool"}
    if is_crop:
        detail = receipts[f"t{views.index(reference)}"]
        assert reference_receipt.items() <= detail.items()
        if "skill_image" in reference_args:
            assert "crop_pixels" not in detail
        else:
            assert detail["crop_pixels"] == "baseline"
        reference_receipt = detail
    assert receipts == {f"t{i}": reference_receipt if view == reference else pair_receipt
                        for i, view in enumerate(views)}
    assert len(list(_tool_images(combined))) == 2
    pair_index = views.index(pair)
    (pair_parts,) = [parts for msg in combined if (parts := _tool_image_parts(msg))
                     and f"tool_call_id=t{pair_index}" in parts[0]["text"]]
    (reference_parts,) = [parts for msg in combined if (parts := _tool_image_parts(msg))
                          and f"tool_call_id=t{1 - pair_index}" in parts[0]["text"]]
    assert len(pair_parts) == len(reference_parts) == 2
    if is_crop:
        label = reference_args["ids"][0] if "ids" in reference_args else "skill_image"
        assert f"{label} (12,16) 80x40" in reference_parts[0]["text"]
    if is_sheet:
        assert sheet_caption in reference_parts[0]["text"]
    assert "thumbnail 96x48" in pair_parts[0]["text"] and "overview 320x160" in pair_parts[0]["text"]

    def pixels(request, reference_color):
        sizes = []
        for part in _tool_images(request):
            url = part["image_url"]["url"]
            with Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))) as image:
                sizes.append(image.size)
                if image.size == reference_size:
                    assert image.getpixel((40, 20)) == pytest.approx(reference_color, abs=3)
                    if is_sheet:
                        assert image.getpixel((120, 20)) == pytest.approx((128, 0, 128), abs=3)
                else:
                    assert image.size == (320, 216)
                    assert image.getpixel((48, 24)) == pytest.approx((255, 0, 0), abs=3)
                    assert image.getpixel((160, 136)) == pytest.approx((0, 0, 255), abs=3)
        assert sorted(sizes) == [reference_size, (320, 216)]

    pixels(combined, (0, 255, 0))
    reference_url = planner_image_url(reference_png, review_detail=is_crop or is_sheet)
    assert reference_parts[1]["image_url"]["url"] == reference_url
    if is_sheet:
        assert reference_url != planner_image_url(reference_png)
    skill_preview = "skill_image" in reference_args
    assert rig.mcp == ([*views, reference] if skill_preview else views)
    pixels(rig.requests[-1], (255, 255, 0) if skill_preview else (0, 255, 0))
    if is_sheet:
        assert reference_url in [part["image_url"]["url"] for part in _tool_images(rig.requests[-1])]


def test_same_design_pair_only_combines_with_a_native_detail():
    from ComfyArt.bot.local_llm import _pack_comparison_views

    ids = ["shape:detail"]
    rect = dict(x=0, y=4, width=200, height=120)
    for extra, packed in [
        ({}, False), (dict(thumbnail_width=160), False),
        (dict(crop=rect, max_px=128), False), (dict(crop=dict(rect, x=-1)), False),
        (dict(crop=dict(rect, preview_width=180)), False),
        (dict(crop=dict(rect, preview_width=200)), True),
    ]:
        pair = dict(name="view_canvas", args=dict(ids=ids, thumbnail_width=96))
        _pack_comparison_views([pair, dict(name="view_canvas", args=dict(ids=ids, **extra))])
        assert ("packed_key" in pair) == packed


def test_serial_review_rejects_displaced_or_invalidated_pixels():
    from ComfyArt.bot.local_llm import _prior_review_view, _ReviewView

    caption = {"type": "text", "text": "Images returned by view_canvas: tool_call_id=a"}
    image = {"type": "image_url"}
    source = _ReviewView([caption, image], "view:1024:loose:1", None)
    visible = [((source.key,), image)]
    messages = [{"role": "user", "content": source.parts}, {"role": "assistant"}]
    assert _prior_review_view(source, messages, visible, {source.key}) is source
    assert _prior_review_view(source, messages, visible, set()) is None
    assert _prior_review_view(source, messages, [((), image.copy())], {source.key}) is None
    assert _prior_review_view(source, messages[1:], visible, {source.key}) is None
