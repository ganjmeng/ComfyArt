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
from unittest.mock import AsyncMock

import pytest

from ComfyArt.api import mcp
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.guide import HOST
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


PROTECT = {"left": 0, "top": 0.2, "right": 0.75, "bottom": 1}


async def test_adjust_image_schema_is_shared():
    response = await mcp._dispatch(_rpc("tools/list"), external=True)
    assert "adjust_image" in HOST.core_tools
    schema = next(t["inputSchema"] for t in response["result"]["tools"] if t["name"] == "adjust_image")
    assert set(schema["required"]) == {"id", "adjust"}
    assert schema["additionalProperties"] is False
    branches = {item["type"]: item for item in schema["properties"]["adjust"]["anyOf"]}
    assert set(branches) == {"object", "null"}
    patch = branches["object"]
    assert patch["additionalProperties"] is False and patch["minProperties"] == 1
    signed = {"exposure", "contrast", "highlights", "shadows", "whites", "blacks", "saturation",
              "vibrance", "temperature", "tint", "clarity", "vignette"}
    unsigned = {"sharpen", "grain", "bloom", "glamour"}
    properties = patch["properties"]
    assert set(properties) == signed | unsigned | {"hue_range", "protect", "region"}
    for name in signed | unsigned:
        field = properties[name]
        assert (field["type"], field["minimum"], field["maximum"]) == ("integer", -100 if name in signed else 0, 100)
    hue_branches = {field["type"]: field for field in properties["hue_range"]["anyOf"]}
    assert set(hue_branches) == {"object", "null"}
    hue_range = hue_branches["object"]
    assert hue_range["additionalProperties"] is False
    assert set(hue_range["required"]) == set(hue_range["properties"]) == {"center", "radius"}
    for name, minimum, maximum in (("center", 0, 359), ("radius", 1, 180)):
        field = hue_range["properties"][name]
        assert (field["type"], field["minimum"], field["maximum"]) == ("integer", minimum, maximum)

    for mask in ("protect", "region"):
        mask_branches = {field["type"]: field for field in properties[mask]["anyOf"]}
        assert set(mask_branches) == {"object", "null"}
        bounds = mask_branches["object"]
        assert bounds["additionalProperties"] is False
        assert set(bounds["required"]) == set(PROTECT)
        assert set(bounds["properties"]) == {*PROTECT, "feather"}
        for name, field in bounds["properties"].items():
            assert (field["type"], field["minimum"], field["maximum"]) == (
                "number", 0, 0.25 if name == "feather" else 1,
            )


@pytest.mark.parametrize("adjust", [
    pytest.param({"exposure": -100, "saturation": 100, "sharpen": 0, "bloom": 100}, id="patch"),
    pytest.param({"hue_range": {"center": 0, "radius": 180}}, id="range-only"),
    pytest.param({"saturation": -100, "hue_range": {"center": 359, "radius": 1}}, id="scoped-patch"),
    pytest.param({"hue_range": None, "protect": PROTECT}, id="clear-range-set-protection"),
    pytest.param({"protect": {**PROTECT, "feather": 0.25}}, id="feathered-protection"),
    pytest.param({"protect": None}, id="clear-protection"),
    pytest.param({"region": {**PROTECT, "feather": 0.25}, "protect": PROTECT}, id="patch-region-and-protection"),
    pytest.param({"region": None}, id="clear-region"),
    pytest.param(None, id="reset"),
])
async def test_adjust_image_relays_patch_or_reset(monkeypatch, adjust):
    args = {"id": "shape:img1", "adjust": adjust}
    reply = {"id": "shape:img1"}
    browser = AsyncMock(return_value=reply)
    monkeypatch.setattr(canvas, "submit_command", browser)
    data = await mcp._dispatch(_rpc("tools/call", {"name": "adjust_image", "arguments": args}), external=True)
    assert browser.await_count == 1
    assert browser.await_args.args[:2] == ("adjust_image", args)
    assert data["result"]["isError"] is False
    assert _payload(data) == reply


@pytest.mark.parametrize("args", [
    {"adjust": None}, {"id": "shape:img1"},
    {"id": "loose:1", "adjust": None}, {"id": "shape:", "adjust": None},
    {"id": "shape:img 1", "adjust": None}, {"id": "shape:img1", "adjust": None, "extra": True},
] + [{"id": "shape:img1", "adjust": adjust} for adjust in (
    {}, [], {"": 10}, {"exposure": 10, "unknown": 10},
    {"exposure": -101}, {"saturation": 101},
    {"sharpen": -1}, {"grain": -1}, {"bloom": -1}, {"glamour": -1},
    {"contrast": True}, {"contrast": 1.5}, {"contrast": "1"},
    {"contrast": float("nan")}, {"contrast": float("inf")},
    {"hue_range": []}, {"hue_range": {}}, {"hue_range": {"center": 0}},
    {"hue_range": {"radius": 10}}, {"hue_range": {"center": 0, "radius": 10, "extra": 1}},
    {"hue_range": {"center": -1, "radius": 10}}, {"hue_range": {"center": 360, "radius": 10}},
    {"hue_range": {"center": 0, "radius": 0}}, {"hue_range": {"center": 0, "radius": 181}},
    {"hue_range": {"center": True, "radius": 10}}, {"hue_range": {"center": 0, "radius": 1.5}},
    {"hue_range": {"center": 0, "radius": "10"}},
    *({field: value} for field in ("protect", "region") for value in (
        [PROTECT], {"left": 0}, {**PROTECT, "extra": 1},
        {**PROTECT, "left": -0.1}, {**PROTECT, "bottom": 1.1},
        {**PROTECT, "left": 0.75}, {**PROTECT, "top": 0.9, "bottom": 0.8},
        {**PROTECT, "right": True}, {**PROTECT, "top": "0.2"},
        {**PROTECT, "right": float("nan")}, {**PROTECT, "bottom": float("inf")},
        {**PROTECT, "feather": -0.01}, {**PROTECT, "feather": 0.251},
        {**PROTECT, "feather": False}, {**PROTECT, "feather": None},
    )),
)])
async def test_adjust_image_rejects_invalid_arguments_before_dispatch(monkeypatch, args):
    browser = AsyncMock()
    monkeypatch.setattr(canvas, "submit_command", browser)
    data = await mcp._dispatch(_rpc("tools/call", {"name": "adjust_image", "arguments": args}), external=True)
    assert data["result"]["isError"] is True
    assert "ValueError" in _text(data)
    browser.assert_not_awaited()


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


async def test_view_canvas_does_not_silently_skip_color_sampling(monkeypatch):
    response = await mcp._dispatch(_rpc("tools/list"), external=True)
    schema = next(t["inputSchema"] for t in response["result"]["tools"] if t["name"] == "view_canvas")
    for region in (schema["properties"]["crop"], schema["properties"]["tile_crops"]["items"]):
        assert region["properties"]["sample_color"]["type"] == "boolean"
        assert "sample_color" not in region["required"]
    args = {"ids": ["shape:img1"], "crop": {"x": 0, "y": 0, "width": 4, "height": 2, "sample_color": True}}
    response_data = {"width": 4, "height": 2, "png": "AA=="}
    browser = AsyncMock(side_effect=lambda *a, **kw: response_data.copy())
    monkeypatch.setattr(canvas, "submit_command", browser)

    async def view(arguments):
        return await mcp._dispatch(_rpc("tools/call", {"name": "view_canvas", "arguments": arguments}), external=True)

    data = await view(args)
    assert data["result"]["isError"] and "color sample" in _text(data)
    assert browser.await_args.args[:2] == ("view_canvas", args)

    legacy_sample = {"opaque_pixels": 5, "median_rgb": [1, 2, 3]}
    response_data["color_sample"] = legacy_sample
    data = await view(args)
    assert data["result"]["isError"] is False
    assert _payload(data)["color_sample"] == legacy_sample

    rect = {k: v for k, v in args["crop"].items() if k != "sample_color"}
    sheet = {"ids": args["ids"] * 2, "contact_sheet": True, "tile_crops": [args["crop"], {**rect, "x": 4}]}
    response_data.update(id="shape:img1", crop=rect, source_width=8, source_height=2)
    for invalid_sample in (
        None,
        {**legacy_sample, "opaque_pixels": 9},
        {**legacy_sample, "black_pixels": 1},
        {**legacy_sample, "white_pixels": 1},
        {**legacy_sample, "black_pixels": True, "white_pixels": 1},
        {**legacy_sample, "black_pixels": 1, "white_pixels": False},
        {**legacy_sample, "black_pixels": -1, "white_pixels": 1},
        {**legacy_sample, "black_pixels": 0, "white_pixels": 6},
        {**legacy_sample, "black_pixels": 3, "white_pixels": 3},
    ):
        response_data["color_sample"] = invalid_sample
        for arguments in (args, sheet):
            result = await view(arguments)
            assert result["result"]["isError"] and "color sample" in _text(result), invalid_sample
