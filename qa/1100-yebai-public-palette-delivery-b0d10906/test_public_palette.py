"""Public Agent MCP follow-through in the existing exact paid-original browser replay."""

from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from PIL import Image, ImageChops
from playwright.async_api import Page

from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, local_agent, ws_forward  # noqa: F401
from test_e2e_comment_edit import app_url  # noqa: F401
import test_creator_replay as replay
from test_creator_replay import mock_ws  # noqa: F401


async def test_public_palette_before_protected_picker(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    layout = json.loads(Path(os.environ["YEBAI_SWATCH_LAYOUT"]).read_text())
    width, height = layout["pixels"]
    specs = layout["boards"]
    out = Path(os.environ["YEBAI_ARTIFACTS"])
    original_dir = Path(os.environ["YEBAI_PAID_ORIGINALS"])
    source_fixture = replay.scripted
    actual_screenshot = Page.screenshot
    frame_ids = {}
    frame_contents = []
    records = {}

    def with_palette(state, *, mode):
        frozen = source_fixture(state, mode=mode)
        deferred_choice = None

        def tool_batch(index, items):
            reply = _calls(*items)
            for i, (call, (name, args)) in enumerate(zip(reply["choices"][0]["message"]["tool_calls"], items, strict=True)):
                call["id"] = f"palette-{index}-{i}"
                state["fixture_trace"].append({"step": index, "tool": name, "arguments": args})
            return reply

        def respond(messages, index):
            nonlocal deferred_choice
            if index < 8:
                return frozen(messages, index)
            if index == 8:
                deferred_choice = frozen(messages, index)
                ask = state["fixture_trace"].pop()
                assert ask["tool"] == "ask_user"
                return tool_batch(index, [("get_canvas", {})])
            if index == 9:
                current = _last_tool_json(messages, "shapes")
                offers = dict(zip("ABC", state["boards"], strict=True))
                items = {item["id"]: item for item in current["shapes"]}
                first = min(items[asset["shape"]]["x"] for asset in offers.values())
                bottom = max(items[asset["shape"]]["y"] + items[asset["shape"]]["height"] for asset in offers.values())
                frames = []
                for i, spec in enumerate(specs):
                    direction = spec["direction"]
                    asset = offers[direction]
                    shape = items[asset["shape"]]
                    assert shape["type"] == "image" and shape["url"] == asset["src"]
                    assert shape["pixels"] == f"{width}x{height}" and shape["width"] * 9 == shape["height"] * 16
                    x, y = first + i * (width + 160), bottom + 200
                    frame_contents.append({"id": shape["id"], "x": x, "y": y, "width": width, "height": height})
                    frames.append(("create_frame", {"name": f"{direction} · {spec['label']}", "x": x,
                                     "y": y, "width": width, "height": height}))
                return tool_batch(index, frames)
            if index == 10:
                frames = [json.loads(message["content"]) for message in messages[-2:]]
                frame_ids.update({spec["direction"]: frame["id"] for spec, frame in zip(specs, frames, strict=True)})
                return tool_batch(index, [("update_shapes", {"updates": [
                    {**image, "frame": frame["id"]} for image, frame in zip(frame_contents, frames, strict=True)]})])
            if index == 11:
                assert json.loads(messages[-1]["content"])["updated"] == [image["id"] for image in frame_contents]
                overlay = []
                for spec in specs:
                    frame = frame_ids[spec["direction"]]

                    def label(value, x, y, wrap, size=32):
                        return "add_text", {"frame": frame, "text": value, "x": x, "y": y, "width": wrap,
                                            "font_size": size, "font": "Noto Sans CJK SC", "color": spec["text_color"]}

                    overlay.append(label("色板", 368, 1372, 116, 34))
                    for i, chip in enumerate(spec["swatches"]):
                        x = 530 + i * 353
                        overlay.append(("add_shape", {"frame": frame, "kind": "rect", "x": x, "y": 1377, "width": 40,
                                                      "height": 33, "fill": chip["hex"], "stroke": spec["stroke"]}))
                        overlay.append(label(f"{chip['name']}  {chip['hex']}", x + 53, 1373, 286))
                return tool_batch(index, overlay)
            assert index == 12, index
            assert all(json.loads(message["content"])["id"].startswith("shape:") for message in messages[-22:])
            state["fixture_trace"].append({"step": index, "tool": "ask_user"})
            return deferred_choice

        return respond

    async def screenshot(page, **kwargs):
        image = await actual_screenshot(page, **kwargs)
        if Path(str(kwargs.get("path", ""))).name != "03-boards-direction-pending.png":
            return image
        for spec in specs:
            direction = spec["direction"]
            frame = frame_ids[direction]
            captured = await page.evaluate("""async frame => {
                const editor = window.__caEditor;
                const shapes = editor.getSortedChildIdsForParent(frame).map(id => editor.getShape(id));
                const view = await editor.toImage([frame], {format:'png', scale:1, pixelRatio:1, background:false, padding:0});
                const png = await new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload=() => resolve(reader.result.split(',')[1]);
                    reader.onerror=reject;
                    reader.readAsDataURL(view.blob);
                });
                return {png, shapes:shapes.map(s=>({type:s.type,text:s.props.text,fill:s.props.fill}))};
            }""", frame)
            assert Counter(shape["type"] for shape in captured["shapes"]) == {"image": 1, "ca-shape": 5, "ca-text": 6}
            assert sorted(shape["fill"] for shape in captured["shapes"] if shape["type"] == "ca-shape") == sorted(
                chip["hex"] for chip in spec["swatches"])
            raw = b64decode(captured["png"])
            original = (original_dir / spec["file"]).read_bytes()
            assert sha256(original).hexdigest() == spec["sha256"]
            with Image.open(BytesIO(raw)) as composed, Image.open(BytesIO(original)) as source:
                assert composed.size == source.size == (width, height)
                bounds = ImageChops.difference(composed.convert("RGB"), source.convert("RGB")).getbbox()
            left, top, right, bottom = bounds
            region = layout["footer"]
            assert left >= region["left"] and top >= region["top"] and right <= region["right"] and bottom <= region["bottom"]
            await page.evaluate("""frame => {const editor=window.__caEditor;
                editor.zoomToBounds(editor.getShapePageBounds(frame), {inset:45,animation:{duration:0}}); }""", frame)
            await page.locator('img.tl-image').last.evaluate("node => node.decode()")
            await actual_screenshot(page, path=out / f"direction-{direction.lower()}-with-picker.jpg", quality=90)
            records[direction] = {"source_sha256": spec["sha256"], "export_sha256": sha256(raw).hexdigest(),
                                  "pixels": [width, height], "footer_only_diff": list(bounds), "objects": captured["shapes"]}
        return image

    monkeypatch.setattr(replay, "scripted", with_palette)
    monkeypatch.setattr(Page, "screenshot", screenshot)
    await replay.test_yebai_generated_choice(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    base = json.loads((out / "evidence.json").read_text())
    names = {"get_canvas", "create_frame", "update_shapes", "add_shape", "add_text"}
    calls = [entry for entry in base["mcp_http"] if entry["method"] == "tools/call" and entry["tool"] in names]
    counts = Counter(entry["tool"] for entry in calls)
    assert counts == {"get_canvas": 1, "create_frame": 2, "update_shapes": 1, "add_shape": 10, "add_text": 12}
    assert all(not entry["is_error"] and not entry["rpc_error"] for entry in calls)
    assert len(records) == 2 and base["verified"] and base["stopped_at"] == "unselected_direction"
    assert len(base["starts"]) == 1 and len(base["confirmations"]) == 1
    receipt = {"pin": base["pins"], "boards": records, "public_mcp_calls": counts,
               "direction_options": base["pending_direction"], "confirmed_simulated_start": 1, "stage_two_quotes": 0,
               "archived_provider_replays": len(base["rows"]), "external_provider_requests": 0, "new_cost_usd": 0}
    (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
