"""#33 PR2: mock happy (+ one error each where feasible) for local canvas tools
that lack dedicated mocks.

Drives the real MCP relay (`/comfyart/mcp` → page command → `/comfyart/mcp_command_result`)
with a stub page, same pattern as `tests/test_mcp.py`. Result shapes mirror
`src/botLayout.ts` / `src/botCommands.ts` and the agent-regression FakePage.

$0 only: no Playwright, no WaveSpeed, no paid submit.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from ComfyArt.api.mcp_tools import canvas
from conftest import SENT
from server import PromptServer


async def _open(client, project="p", tab="tab-1"):
    PromptServer.instance.sockets[tab] = object()
    await client.post("/comfyart/mcp_page", json={"client_id": tab, "project": project})


def _rpc(method, params=None, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}


async def _answer_commands(client, reply):
    for _ in range(200):
        commands = [d for e, d in SENT if e == "comfyart-mcp-command"]
        if commands:
            SENT.clear()
            for c in commands:
                await client.post("/comfyart/mcp_command_result", json={"command_id": c["id"], **reply(c)})
            return commands
        await asyncio.sleep(0.01)
    raise AssertionError("no command was sent")


async def _call(client, name: str, args: dict):
    return asyncio.create_task(
        client.post("/comfyart/mcp", json=_rpc("tools/call", {"name": name, "arguments": args}))
    )


def _text(data: dict) -> str:
    return data["result"]["content"][0]["text"]


def _payload(data: dict) -> dict:
    return json.loads(_text(data))


async def test_get_canvas_reports_only_same_frame_text_box_overlaps(monkeypatch):
    first = {"id": "shape:a", "type": "ca-text", "name": "Title", "frame": "shape:f",
             "x": 10, "y": 20, "width": 100, "height": 40}
    shapes = [first, {**first, "id": "shape:b", "name": "Product", "y": 55}]
    scene = {"page": "page:1", "shapes": shapes}

    async def submit(*args, **kwargs):
        return dict(scene)

    monkeypatch.setattr(canvas, "submit_command", submit)
    get_canvas = canvas.TOOLS["get_canvas"]["handler"]
    assert await get_canvas({}) == {**scene, "text_box_overlaps": [["shape:a", "shape:b"]]}
    for change in ({"frame": "shape:g"}, {"x": 110}, {"y": 60}, {"height": 1},
                   {"name": " "}, {"type": "geo"}, {"frame": None}):
        shapes[1] = {**first, "id": "shape:b", **change}
        assert await get_canvas({}) == scene
    shapes[:] = [{**first, "id": f"shape:{i}"} for i in range(6)]
    assert len((await get_canvas({}))["text_box_overlaps"]) == 8
    scene.clear()
    scene.update(export_revisions={}, shapes=shapes)
    assert await get_canvas({"export_revisions_for": ["shape:f"]}) == scene


async def test_frame_preview_keeps_raw_text_bounds_private(monkeypatch):
    frame = "shape:frame"
    view = canvas.TOOLS["view_canvas"]["handler"]
    reply = {"id": frame, "png": "bytes"}

    async def submit(*args, **kwargs):
        return dict(reply)

    monkeypatch.setattr(canvas, "submit_command", submit)
    expected = {"id": frame, "_images": [{"data": "bytes", "mime": "image/png"}]}
    assert await view({"ids": [frame]}) == expected  # old browser
    box = {"x": 0, "y": 0, "width": 60, "height": 24}
    reply["_text_boxes"] = [None, {**box, "id": "bad id"}, {**box, "id": "shape:a", "text": "Private copy"},
                            {**box, "id": "shape:b"}]
    overlaps = {"text_box_overlaps": [["shape:a", "shape:b"]]}
    reply.update(source_width=300, source_height=180)
    expected.update(source_width=300, source_height=180)
    assert await view({"ids": [frame]}) == {**expected, **overlaps}
    bounds = {"x": 0, "y": 0, "width": 300, "height": 180}
    for invalid in ({**bounds, "x": True}, {**bounds, "width": 180}):
        reply["bounds"] = expected["bounds"] = invalid
        assert await view({"ids": [frame]}) == {**expected, **overlaps}
    reply["bounds"] = expected["bounds"] = bounds
    for args in ({}, {"ids": ["shape:other"]}, {"ids": [frame, "shape:other"]}, {"ids": [frame], "crop": box}):
        assert await view(args) == expected


@pytest.mark.parametrize(("origin", "size", "box_width", "crop"), [
    ((120, 180), (400, 300), 80, {"x": 66, "y": 55, "width": 168, "height": 149}),
    ((-420, -500), (220, 180), 80, {"x": 66, "y": 55, "width": 154, "height": 125}),
    ((120, 180), (2000, 1500), 970, {"x": 83, "y": 55, "width": 1024, "height": 149}),
    ((120, 180), (2000, 1500), 1100, None),
], ids=["scaled-preview", "negative-origin-clipped", "reduced-margin", "too-wide"])
async def test_frame_preview_text_overlap_crop_uses_first_pair_in_source_pixels(monkeypatch, origin, size, box_width, crop):
    frame = "shape:frame"
    x, y = origin
    width, height = size

    async def submit(*args, **kwargs):
        return {
            "id": frame, "png": "bytes", "width": 64, "height": round(height * 64 / width),
            "source_width": width, "source_height": height,
            "bounds": {"x": x, "y": y, "width": width, "height": height},
            "_text_boxes": [
                {"id": "shape:a", "x": x + 90, "y": y + 100, "width": box_width, "height": 40},
                {"id": "shape:b", "x": x + 130, "y": y + 119, "width": box_width, "height": 40},
                {"id": "shape:c", "x": x + 180, "y": y + 124, "width": 35, "height": 40},
            ],
        }

    monkeypatch.setattr(canvas, "submit_command", submit)
    result = await canvas.TOOLS["view_canvas"]["handler"]({"ids": [frame], "max_px": 64})
    assert result["text_box_overlaps"][0] == ["shape:a", "shape:b"]
    assert len(result["text_box_overlaps"]) >= 2
    assert "_text_boxes" not in result
    if crop is None:
        assert "text_overlap_crop" not in result
    else:
        assert result["text_overlap_crop"] == crop


def test_reduced_frame_locates_two_small_text_boxes_without_returning_copy():
    preview = dict(id="shape:f", width=768, height=1024, source_width=1536, source_height=2048,
                   bounds=dict(x=-700, y=50, width=1536, height=2048))
    boxes = [
        dict(id="shape:title", x=-641, y=176, width=658, height=400),
        dict(id="shape:caption", x=-635, y=1938, width=350, height=53),
        dict(id="shape:vertical", x=38, y=208, width=60, height=318, text="Private"),
        dict(id="shape:hidden", x=-705, y=55, width=10, height=10),
        dict(id="shape:wide", x=-690, y=805, width=1100, height=4),
    ]
    hints = canvas._text_box_hints(boxes, preview=preview)
    assert hints == {"text_detail_crops": [
        {"id": "shape:caption", "crop": dict(x=1, y=1824, width=478, height=181)},
        {"id": "shape:vertical", "crop": dict(x=674, y=94, width=188, height=446)},
    ]}
    assert not canvas._text_box_hints(boxes, preview={**preview, "width": 1536, "height": 2048})
    assert not canvas._text_box_hints(boxes, preview={**preview, "height": True})
    # Even if the overlap list fills early, inspect later labels in this batch.
    stacked = [{**boxes[0], "id": f"shape:{i}"} for i in range(6)]
    crowded = canvas._text_box_hints(stacked + boxes[1:], preview=preview)
    assert len(crowded["text_box_overlaps"]) == 8
    assert crowded["text_detail_crops"] == hints["text_detail_crops"]


def test_canvas_pagination_drops_cross_page_overlap_hints():
    from ComfyArt.bot.local_llm import TOOL_RESULT_CAP, cap_tool_result

    shapes = [{"id": sid, "name": "x" * (TOOL_RESULT_CAP // 2)} for sid in ("shape:a", "shape:b")]
    raw = json.dumps({"page": "page:1", "shapes": shapes, "text_box_overlaps": [["shape:a", "shape:b"]]})
    page = json.loads(cap_tool_result(raw, "get_canvas", {}, "en"))
    assert page["shapes"] == shapes[:1] and page["next_offset"] == 1
    assert "text_box_overlaps" not in page


# --- vectorize_image ---------------------------------------------------------------------------------

async def test_vectorize_image_happy(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "vectorize_image", {"id": "shape:img1"})
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:svg1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "vectorize_image"
    assert commands[0]["args"] == {"id": "shape:img1"}
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:svg1"}


async def test_vectorize_image_error_not_an_image(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "vectorize_image", {"id": "shape:txt1"})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "shape:txt1 is not an image"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "not an image" in _text(data)


# --- place_design ------------------------------------------------------------------------------------

async def test_place_design_happy(bot_client):
    await _open(bot_client)
    args = {"id": "shape:mock1", "design": "shape:logo", "x": 0.5, "y": 0.4, "scale": 0.6}
    call = await _call(bot_client, "place_design", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"updated": "shape:mock1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "place_design"
    assert commands[0]["args"]["id"] == "shape:mock1"
    assert commands[0]["args"]["design"] == "shape:logo"
    assert data["result"]["isError"] is False
    assert _payload(data) == {"updated": "shape:mock1"}


async def test_place_design_error_not_a_mockup(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "place_design", {"id": "shape:img1"})
    await _answer_commands(
        bot_client,
        lambda c: {"ok": False, "error": "shape:img1 is not a mockup — make one with create_mockup"},
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "not a mockup" in _text(data)


# --- place_html --------------------------------------------------------------------------------------

async def test_place_html_happy(bot_client):
    await _open(bot_client)
    html = """<!doctype html><a data-nav href="#intro">Read</a><h1 id="intro">Hi</h1>
    <script>const link = document.querySelector('a[data-nav]'); link.onclick = () => document.title = link.hash</script>"""
    call = await _call(bot_client, "place_html", {"html": html, "name": "Landing", "width": 800, "height": 600})
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:html1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "place_html"
    assert commands[0]["args"]["html"] == html
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:html1"}


async def test_place_html_error_bad_html(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "place_html", {"html": ""})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "html must be a complete document"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "html" in _text(data).lower()


# --- create_slides -----------------------------------------------------------------------------------

async def test_create_slides_happy_local_frames(bot_client):
    """Slides without image prompts stay local (frames + text only); page mock returns frames."""
    await _open(bot_client)
    slides = {
        "title": "Product",
        "slides": [
            {"title": "Intro", "bullets": ["a", "b"]},
            {"title": "Next", "bullets": ["c"]},
        ],
    }
    call = await _call(bot_client, "create_slides", slides)
    commands = await _answer_commands(
        bot_client,
        lambda c: {
            "ok": True,
            "result": {"frames": ["shape:f1", "shape:f2"], "ids": []},
        },
    )
    data = await (await call).json()
    assert commands[0]["action"] == "create_slides"
    assert commands[0]["args"]["title"] == "Product"
    assert len(commands[0]["args"]["slides"]) == 2
    assert data["result"]["isError"] is False
    assert _payload(data)["frames"] == ["shape:f1", "shape:f2"]
    assert _payload(data)["ids"] == []


async def test_create_slides_error_empty_slides(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "create_slides", {"title": "Empty", "slides": []})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "slides must be a non-empty array"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "non-empty" in _text(data)


# --- add_text / add_shape / create_frame -------------------------------------------------------------

async def test_add_text_happy(bot_client):
    await _open(bot_client)
    args = {"text": "BIG SALE", "font": "Inter", "color": "#FF5A1F", "font_size": 96, "font_weight": 700}
    call = await _call(bot_client, "add_text", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:t1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "add_text"
    assert commands[0]["args"]["text"] == "BIG SALE"
    assert commands[0]["args"]["font_weight"] == 700
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:t1"}


async def test_add_text_error_missing_frame(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "add_text", {"text": "x", "frame": "shape:missing"})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "no shape shape:missing"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)


async def test_add_text_invalid_weight_is_actionable_before_browser_dispatch(bot_client):
    await _open(bot_client)
    args = {"text": "Title", "font_weight": 1001}
    call = await _call(bot_client, "add_text", args)
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "font_weight must be an integer from 1 to 1000" in _text(data)
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


async def test_add_shape_happy(bot_client):
    await _open(bot_client)
    args = {"kind": "rect", "width": 200, "height": 100, "fill": "#112233"}
    call = await _call(bot_client, "add_shape", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:v1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "add_shape"
    assert commands[0]["args"]["kind"] == "rect"
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:v1"}


@pytest.mark.parametrize("change", [
    {"frame": None},
    {"items": []},
    {"fill": "#112233"},
    {"end_x": 100001},
    {"end_x": 2},
    {"bend": -21},
    {"stroke": "#123"},
    {"stroke_width": 65},
])
async def test_add_shape_rejects_invalid_arrow_before_browser(bot_client, change):
    await _open(bot_client)
    args = {"kind": "arrow", "frame": "shape:board", "x": 0, "y": 0, "end_x": 40, "end_y": 0, **change}
    call = await _call(bot_client, "add_shape", args)
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


@pytest.mark.parametrize("gradient_type", ["linear", "radial"])
async def test_add_shape_forwards_editable_gradient(bot_client, gradient_type):
    await _open(bot_client)
    gradient = {"type": gradient_type, "stops": [
        {"offset": 0, "color": "#123F"},
        {"offset": 0.6, "color": "#11223380"},
        {"offset": 1, "color": "#11223300"},
    ]}
    if gradient_type == "linear":
        gradient["angle"] = -90
    args = {"kind": "rect", "width": 200, "height": 40, "gradient": gradient}
    call = await _call(bot_client, "add_shape", args)
    [command] = await _answer_commands(
        bot_client, lambda _: {"ok": True, "result": {"id": "shape:fade"}}
    )
    assert command["action"] == "add_shape" and command["args"] == args
    assert _payload(await (await call).json()) == {"id": "shape:fade"}


_VALID_FADE = [{"offset": 0, "color": "#112233"}, {"offset": 1, "color": "#11223300"}]
_GRADIENT_PLACEMENT = {"kind": "rect", "frame": "shape:board", "x": 12, "y": -4, "width": 200,
                       "height": 40, "gradient": {"type": "linear", "stops": _VALID_FADE}}


@pytest.mark.parametrize("change, error", [
    ({"items": []}, "single shape"),
    ({"fill": "#000"}, "instead of fill"),
    ({}, "requires"),
    ({"frame": "page:one"}, "artboard id"), ({"width": 0}, "positive width and height"),
    ({"x": float("nan")}, "geometry must be finite"), ({"height": True}, "geometry must be finite"),
    ({"gradient": {"type": "linear", "stops": []}}, "gradient.stops"),
])
async def test_dedicated_gradient_rejects_invalid_inputs_before_browser(bot_client, change, error):
    await _open(bot_client)
    args = {**_GRADIENT_PLACEMENT, **change}
    if change == {}:
        del args["gradient"]
    call = await _call(bot_client, "add_gradient_shape", args)
    data = await (await call).json()
    assert data["result"]["isError"] and error in _text(data)
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


@pytest.mark.parametrize("gradient, error", [
    (None, "gradient must be an object"),
    ({"type": "image", "stops": _VALID_FADE}, "gradient.type"),
    ({"type": "linear", "angle": True, "stops": _VALID_FADE}, "gradient.angle"),
    ({"type": "linear", "angle": float("inf"), "stops": _VALID_FADE}, "gradient.angle"),
    ({"type": "linear", "angle": 361, "stops": _VALID_FADE}, "gradient.angle"),
    ({"type": "linear", "stops": _VALID_FADE[:1]}, "gradient.stops"),
    ({"type": "linear", "stops": _VALID_FADE * 9}, "gradient.stops"),
    ({"type": "linear", "stops": [_VALID_FADE[0], {"offset": 1.1, "color": "#1234"}]}, "offset"),
    ({"type": "linear", "stops": [_VALID_FADE[0], {"offset": float("nan"), "color": "#1234"}]}, "offset"),
    ({"type": "linear", "stops": [_VALID_FADE[0], {"offset": 1, "color": "url(example.png)"}]}, "hex color"),
])
async def test_add_shape_rejects_invalid_gradient_before_browser(bot_client, gradient, error):
    await _open(bot_client)
    call = await _call(bot_client, "add_shape", {"kind": "rect", "gradient": gradient})
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert error in _text(data)
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


async def test_add_shape_error_bad_kind(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "add_shape", {"kind": "triangle"})
    await _answer_commands(
        bot_client,
        lambda c: {"ok": False, "error": "kind must be one of rect, ellipse, polygon, star"},
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "kind must be" in _text(data)


async def test_create_frame_happy(bot_client):
    await _open(bot_client)
    args = {"name": "Board", "width": 1280, "height": 720, "children": ["shape:t1"]}
    call = await _call(bot_client, "create_frame", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:fr1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "create_frame"
    assert commands[0]["args"]["width"] == 1280
    assert commands[0]["args"]["children"] == ["shape:t1"]
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:fr1"}


async def test_create_frame_error_missing_child(bot_client):
    await _open(bot_client)
    call = await _call(
        bot_client, "create_frame", {"width": 100, "height": 100, "children": ["shape:gone"]}
    )
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "no shape shape:gone"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)


# --- update_shapes / delete_shapes -------------------------------------------------------------------

async def test_update_shapes_happy(bot_client):
    await _open(bot_client)
    args = {"updates": [{"id": "shape:t1", "text": "SALE", "color": "#FF0000",
                         "font_size": 22.5, "font_weight": 650}]}
    call = await _call(bot_client, "update_shapes", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"updated": ["shape:t1"]}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "update_shapes"
    assert commands[0]["args"] == args
    assert data["result"]["isError"] is False
    assert _payload(data) == {"updated": ["shape:t1"]}


async def test_update_shapes_error_not_array(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "update_shapes", {"updates": "bad"})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "updates must be an array"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "updates must be an array" in _text(data)


async def test_delete_shapes_happy(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "delete_shapes", {"ids": ["shape:a", "shape:b"]})
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"deleted": ["shape:a", "shape:b"]}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "delete_shapes"
    assert commands[0]["args"]["ids"] == ["shape:a", "shape:b"]
    assert data["result"]["isError"] is False
    assert _payload(data) == {"deleted": ["shape:a", "shape:b"]}


async def test_delete_shapes_error_missing(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "delete_shapes", {"ids": ["shape:missing"]})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "no shape shape:missing"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)


# --- focus (happy; error already in test_mcp.py) -----------------------------------------------------

async def test_focus_happy(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "focus", {"ids": ["shape:t1", "shape:v1"]})
    commands = await _answer_commands(
        bot_client,
        lambda c: {"ok": True, "result": {"selected": ["shape:t1", "shape:v1"]}},
    )
    data = await (await call).json()
    assert commands[0]["action"] == "focus"
    assert commands[0]["args"]["ids"] == ["shape:t1", "shape:v1"]
    assert data["result"]["isError"] is False
    assert _payload(data) == {"selected": ["shape:t1", "shape:v1"]}


async def test_focus_error_missing_shape(bot_client):
    """Error path also covered in test_mcp.py; kept here so the tool has a dedicated pair."""
    await _open(bot_client)
    call = await _call(bot_client, "focus", {"ids": ["shape:x"]})
    await _answer_commands(bot_client, lambda c: {"ok": False, "error": "no shape shape:x"})
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)
