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


async def test_get_canvas_flags_text_outside_its_visible_parent(monkeypatch):
    frame = dict(id="shape:f", type="frame", x=-60, y=300, width=180, height=90)
    text = dict(type="ca-text", frame=frame["id"], name="Title", x=-60, y=300, width=180, height=90)
    shapes = [{**text, "id": f"shape:{i}", **edit} for i, edit in enumerate([
        {"x": -61}, {"y": 299}, {"width": 181}, {"height": 91}, {}, {"x": -70, "height": 1},
        {"y": 299, "name": " "}, {"x": -61, "frame": "shape:other"}, {"x": -61, "type": "image"},
    ])]

    async def submit(*args, **kwargs):
        return {"page": "page:1", "shapes": list(shapes)}

    monkeypatch.setattr(canvas, "submit_command", submit)
    get_canvas = canvas.TOOLS["get_canvas"]["handler"]
    assert "text_box_overflows" not in await get_canvas({})
    shapes.append(frame)
    scene = await get_canvas({})
    assert scene["text_box_overflows"] == [[f"shape:{i}", frame["id"]] for i in range(4)]
    assert len(scene["text_box_overlaps"]) == 8
    shapes.extend({**text, "id": f"shape:extra{i}", "x": 120} for i in range(8))
    assert len((await get_canvas({}))["text_box_overflows"]) == 8


async def test_get_canvas_reports_same_frame_dividers_through_text_boxes(monkeypatch):
    title = dict(id="shape:title", type="ca-text", name="Title", frame="shape:f",
                 x=10, y=20, width=31, height=32)
    rect = dict(type="ca-shape", kind="rect", frame="shape:f", x=10, y=30, width=32, height=4)
    shapes = [title, dict(rect, id="shape:h"), dict(rect, id="shape:v", x=20, y=18, width=4, height=36)]
    for i, edit in enumerate((dict(width=30), dict(width=31), dict(x=9, width=31), dict(y=20), dict(y=48),
                              dict(y=16), dict(width=40, height=5), dict(x=8, y=18, width=36, height=36),
                              dict(frame="shape:other"), dict(kind="ellipse"), dict(type="geo"))):
        shapes.append(dict(rect, id=f"shape:ignored{i}", **edit))

    async def submit(*args, **kwargs):
        return {"page": "page:1", "shapes": shapes}

    monkeypatch.setattr(canvas, "submit_command", submit)
    scene = await canvas.TOOLS["get_canvas"]["handler"]({})
    assert scene["text_box_dividers"] == [["shape:title", "shape:h"], ["shape:title", "shape:v"]]

    from ComfyArt.bot.local_llm import TOOL_RESULT_CAP, cap_tool_result

    # Force the vertical rule onto the next page. Only recheck the visible endpoint.
    shapes[2]["name"] = "x" * TOOL_RESULT_CAP
    page = json.loads(cap_tool_result(json.dumps(scene), "get_canvas", {}, "en"))
    assert page["shapes"] == shapes[:2] and page["next_offset"] == 2
    assert page["text_box_dividers"] == [["shape:title", "shape:h"]]
    assert page["text_box_recheck"] == ["shape:title"]


@pytest.mark.parametrize("headroom", [0, 30, 31, 80, 125, 140])
def test_canvas_pagination_drops_cross_page_overlap_hints(headroom):
    from ComfyArt.bot.local_llm import TOOL_RESULT_CAP, cap_tool_result

    shapes = [
        {"id": f"shape:{key}", "type": "ca-text", "name": "Title", "frame": "shape:f",
         "x": 10, "y": 20 + index, "width": 100, "height": 40}
        for index, key in enumerate("abc")
    ]
    shapes.insert(0, {"id": "shape:f", "type": "frame"})
    first_page = {"page": "page:1", "shapes": shapes[:3], "truncated": True, "next_offset": 10}
    base_size = len(json.dumps(first_page, separators=(",", ":")))
    shapes[1]["name"] += "x" * (TOOL_RESULT_CAP - base_size - headroom)
    shapes[3]["name"] += "x" * 80
    same_page = ["shape:a", "shape:b"]
    overflow = ["shape:a", "shape:f"]
    raw = json.dumps({"page": "page:1", "shapes": shapes,
                      "text_box_overflows": [overflow, ["shape:c", "shape:f"], ["shape:a", "shape:gone"]],
                      "text_box_overlaps": [same_page, ["shape:a", "shape:c"]]})
    assert len(raw) > TOOL_RESULT_CAP
    packed = cap_tool_result(raw, "get_canvas", {"offset": 7}, "en")
    assert len(packed) <= TOOL_RESULT_CAP
    if headroom >= 80:
        first_page["text_box_overlaps"] = [same_page]
    if headroom >= 125:
        first_page["text_box_overflows"] = [overflow]
    # A split pair can prompt a focused read, without exposing any off-page ID.
    if headroom == 30:
        first_page["text_box_partial"] = True
    elif headroom >= 31:
        first_page["text_box_recheck"] = ["shape:a", "shape:f"] if headroom == 140 else ["shape:a"]
    assert json.loads(packed) == first_page


@pytest.mark.parametrize("room", [23, 24, 67, 95, 180])
def test_canvas_page_recovers_visible_pairs_when_long_ids_crowd_out_hints(room):
    from ComfyArt.bot.local_llm import TOOL_RESULT_CAP, cap_tool_result

    rows = [{"id": f"shape:{i:021d}", "type": "ca-text", "name": "Title"} for i in range(4)]
    scene = {"page": "page:1", "shapes": rows}
    rows[0]["name"] += "x" * (TOOL_RESULT_CAP - room - len(json.dumps(scene, separators=(",", ":"))))
    pairs = [[rows[i]["id"], rows[i + 1]["id"]] for i in (0, 2)]
    raw = json.dumps({**scene, "text_box_overlaps": pairs}, indent=2)
    packed = cap_tool_result(raw, "get_canvas", {"offset": 17}, "en")
    assert len(packed) <= TOOL_RESULT_CAP
    if room == 24:
        scene["text_box_partial"] = True
    elif room in (67, 95):
        scene["text_box_overlap_rows"] = [[0, 1], [2, 3]]
    elif room == 180:
        scene["text_box_overlaps"] = pairs
    assert json.loads(packed) == scene


@pytest.mark.parametrize(("hint_key", "rows_key", "target_type"), [
    ("text_box_overflows", "text_box_overflow_rows", "frame"),
    ("text_box_dividers", "text_box_divider_rows", "ca-shape"),
])
def test_canvas_page_compact_hints_use_visible_rows_only(hint_key, rows_key, target_type):
    from ComfyArt.bot.local_llm import TOOL_RESULT_CAP, cap_tool_result

    rows = [{"id": "shape:" + "t" * 21, "type": "ca-text", "name": "Title"},
            {"id": "shape:" + "f" * 21, "type": target_type}]
    scene = {"page": "page:1", "shapes": rows}
    rows[0]["name"] += "x" * (TOOL_RESULT_CAP - 60 - len(json.dumps(scene, separators=(",", ":"))))
    pairs = [[rows[0]["id"], rows[1]["id"]], [rows[0]["id"], "shape:missing"]]
    raw = json.dumps({**scene, hint_key: pairs})
    assert json.loads(cap_tool_result(raw, "get_canvas", {}, "en")) == {
        **scene, rows_key: [[0, 1]],
    }
    if hint_key == "text_box_dividers":
        # Both groups together cost more than 60 chars. Don't lose the original warning.
        rows.append({"id": "shape:" + "x" * 21, "type": "ca-text"})
        rows[0]["name"] = ""
        rows[0]["name"] = "x" * (TOOL_RESULT_CAP - 60 - len(json.dumps(scene, separators=(",", ":"))))
        raw = json.dumps({**scene, hint_key: pairs, "text_box_overlaps": [[rows[0]["id"], rows[2]["id"]]]})
        assert json.loads(cap_tool_result(raw, "get_canvas", {}, "en")) == {
            **scene, "text_box_overlap_rows": [[0, 2]], "text_box_partial": True,
        }


def test_overflow_limit_prefers_pairs_complete_in_an_earlier_prefix():
    frame = dict(type="frame", x=0, y=0, width=100, height=100)
    text = dict(type="ca-text", name="Title", x=-5, y=0, width=40, height=10)
    rows = [dict(frame, id="shape:early")]
    rows.extend(dict(text, id=f"shape:{i}", frame="shape:late", y=i * 10) for i in range(8))
    rows.extend([dict(text, id="shape:visible", frame="shape:early"), dict(frame, id="shape:late")])
    pairs = canvas._text_box_hints(rows)["text_box_overflows"]
    assert pairs == [["shape:visible", "shape:early"]] + [[f"shape:{i}", "shape:late"] for i in range(7)]


def test_canvas_page_leaves_room_for_both_kinds_of_review():
    from ComfyArt.bot.local_llm import TOOL_RESULT_CAP, cap_tool_result

    shapes = [dict(id="shape:f", type="frame", x=0, y=0, width=100, height=100)]
    shapes.extend(dict(id=f"shape:{i}", type="ca-text", frame="shape:f", name="Title",
                       x=i - 1, y=0, width=40, height=30) for i in range(4))
    hints = canvas._text_box_hints(shapes)
    expected = {"page": "page:1", "shapes": shapes, "truncated": True, "next_offset": 5,
                "text_box_overlaps": [["shape:0", "shape:1"]], "text_box_overflows": [["shape:0", "shape:f"]]}
    shapes[1]["name"] += "x" * (TOOL_RESULT_CAP - len(json.dumps(expected, separators=(",", ":"))))
    raw = json.dumps({"page": "page:1", "shapes": shapes + [{"id": "shape:last", "name": "x" * 200}], **hints})
    assert json.loads(cap_tool_result(raw, "get_canvas", {}, "en")) == expected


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


async def test_patch_batch_requires_an_updated_tab(bot_client):
    await _open(bot_client)
    rows = [{"id": "shape:a", "text": "New"}, {"id": "shape:b", "text_patch": {"find": "a", "replacement": "b"}}]
    call = await _call(bot_client, "update_shapes", {"updates": rows})
    commands = await _answer_commands(bot_client, lambda c: {"ok": True, "result": {"updated": []}})
    assert commands[0]["args"] == {"_patch_updates": rows}
    assert "unconfirmed" in _text(await (await call).json())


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
