"""Replay three paid direction originals and finish editable palettes before the protected picker."""
from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from statistics import median
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image, ImageChops, ImageDraw
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from ComfyArt.api import mcp_commands
from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, local_agent, ws_forward  # noqa: F401
from test_e2e_comment_edit import app_url  # noqa: F401
import test_creator_replay as replay
from test_creator_replay import mock_ws  # noqa: F401


CANDIDATE = ("b0d10906119358a977a044d1f130b6bfb05d8dcc", "6ed6747749979bc55aad8dd145c932d0a3d63340", "6ff1e99614677786a2638de4f9c19b5ac4ffb541")
KEY_ORDER = ("A", "B", "C", "A-palette")
PICKER = ".ca-q"


def colored_sample(image, x, y):
    pixels = [image.getpixel((i, j)) for i in range(x-2, x+3) for j in range(y-2, y+3)]
    return "#" + "".join(f"{int(median(p[k] for p in pixels)):02X}" for k in range(3))


async def capture(page, frame):
    detail = await page.evaluate("""async frame => {
        await document.fonts.ready;
        const e = window.__caEditor;
        const shapes = e.getSortedChildIdsForParent(frame).map(id => e.getShape(id));
        const view = await e.toImage([frame], {format:'png', scale:1, pixelRatio:1, background:false, padding:0});
        const png = await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result.split(',')[1]);
            reader.onerror = reject;
            reader.readAsDataURL(view.blob);
        });
        return {png, objects:shapes.map(s=>({id:s.id, type:s.type,x:s.x,y:s.y,
            width:s.props.w,height:s.type === "ca-text" ? null : s.props.h,
            text:s.props.text,fill:s.props.fill,font:s.props.font,fontSize:s.props.fontSize,color:s.props.color,
            src:s.props.assetId ? e.getAsset(s.props.assetId)?.props.src : null}))};
    }""", frame)
    return b64decode(detail["png"]), detail["objects"]


async def test_yebai_complete_palette_and_reopen(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    layout = json.loads(Path(os.environ["YEBAI_SWATCH_LAYOUT"]).read_text())
    width, height = layout["pixels"]
    companion = layout["companion"]
    specs = layout["boards"]
    output = Path(os.environ["YEBAI_ARTIFACTS"])
    original_dir = Path(os.environ["YEBAI_PAID_ORIGINALS"])
    left_dir = Path(os.environ["YEBAI_LEFT_ORIGINALS"])
    assert [spec["direction"] for spec in specs] == list("ABC")
    assert width * 9 == height * 16
    source_fixture = replay.scripted
    actual_screenshot = Page.screenshot
    frame_ids = {}
    frame_contents = []
    records = {}
    observed = {}
    right_raw, left_raw = {}, {}

    for spec, pair in zip(specs, layout["frozen_left_originals"], strict=True):
        role = spec["direction"]
        assert pair["direction"] == role
        right_raw[role] = (original_dir / spec["file"]).read_bytes()
        left_raw[role] = (left_dir / pair["lovart"]["file"]).read_bytes()
        assert sha256(right_raw[role]).hexdigest() == spec["sha256"] == pair["comfyart"]["sha256"]
        assert sha256(left_raw[role]).hexdigest() == pair["lovart"]["sha256"]
        with Image.open(BytesIO(right_raw[role])) as source, Image.open(BytesIO(left_raw[role])) as lovart:
            assert source.format == lovart.format == "PNG"
            assert source.size == (width, height) and lovart.size == (2048, 1152)
            rgb = source.convert("RGB")
            assert [colored_sample(rgb, *chip["sample"]) for chip in spec["swatches"]] == [chip["hex"] for chip in spec["swatches"]]

    def with_palette(state, *, mode):
        frozen = source_fixture(state, mode=mode)
        deferred_choice = None

        def tool_batch(index, items):
            reply = _calls(*items)
            for i, (call, (name, args)) in enumerate(zip(reply["choices"][0]["message"]["tool_calls"], items, strict=True)):
                call["id"] = f"complete-palette-{index}-{i}"
                state["fixture_trace"].append({"step": index, "tool": name, "arguments": args})
            return reply

        def swatch_tools(spec):
            role = spec["direction"]
            adjoining = role == "A"
            frame = frame_ids["A-palette" if adjoining else role]
            y = 48 if adjoining else 1372

            def text(value, x, top, wrap, size=32):
                return "add_text", {"frame": frame, "text": value, "x": x, "y": top, "width": wrap,
                                    "font_size": size, "font": "Noto Sans CJK SC", "color": spec["text_color"]}

            result = []
            if adjoining:
                result.append(("add_shape", {"frame": frame, "kind": "rect", "x": 0, "y": 0,
                    "width": companion["width"], "height": companion["height"],
                    "fill": companion["fill"], "stroke": companion["fill"]}))
            result.append(text("色板", 368, y, 116, 34))
            for i, chip in enumerate(spec["swatches"]):
                x = 530 + i * 353
                result.append(("add_shape", {"frame": frame, "kind": "rect", "x": x, "y": y+5,
                    "width": 40, "height": 33, "fill": chip["hex"], "stroke": spec["stroke"]}))
                result.append(text(f"{chip['name']}  {chip['hex']}", x+53, y+1, 286))
            return result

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
                items = {item["id"]: item for item in _last_tool_json(messages, "shapes")["shapes"]}
                offers = dict(zip("ABC", state["boards"], strict=True))
                first = min(items[asset["shape"]]["x"] for asset in offers.values())
                bottom = max(items[asset["shape"]]["y"] + items[asset["shape"]]["height"] for asset in offers.values())
                top = bottom + 200
                frames = []
                for i, spec in enumerate(specs):
                    asset = offers[spec["direction"]]
                    shape = items[asset["shape"]]
                    assert shape["type"] == "image" and shape["url"] == asset["src"]
                    assert shape["pixels"] == f"{width}x{height}"
                    x = first + i * (width + 190)
                    frame_contents.append({"id": shape["id"], "x": x, "y": top, "width": width, "height": height})
                    frames.append(("create_frame", {"name": f"{spec['direction']} · {spec['label']}",
                        "x": x, "y": top, "width": width, "height": height}))
                frames.append(("create_frame", {"name": "A · 路线档案可编辑色板", "x": first,
                    "y": top+height+44, "width": companion["width"], "height": companion["height"]}))
                return tool_batch(index, frames)
            if index == 10:
                frames = [json.loads(message["content"]) for message in messages[-4:]]
                frame_ids.update({role: frame["id"] for role, frame in zip(KEY_ORDER, frames, strict=True)})
                updates = [{**image, "frame": frame_ids[role]}
                           for role, image in zip("ABC", frame_contents, strict=True)]
                return tool_batch(index, [("update_shapes", {"updates": updates})])
            if index == 11:
                assert json.loads(messages[-1]["content"])["updated"] == [image["id"] for image in frame_contents]
                return tool_batch(index, swatch_tools(specs[0]))
            if index == 12:
                assert all(json.loads(message["content"])["id"].startswith("shape:") for message in messages[-12:])
                return tool_batch(index, swatch_tools(specs[1]) + swatch_tools(specs[2]))
            assert index == 13, index
            assert all(json.loads(message["content"])["id"].startswith("shape:") for message in messages[-22:])
            state["fixture_trace"].append({"step": index, "tool": "ask_user"})
            return deferred_choice
        return respond

    async def screenshot(page, **kwargs):
        image = await actual_screenshot(page, **kwargs)
        if Path(str(kwargs.get("path", ""))).name != "03-boards-direction-pending.png":
            return image
        before = {}
        for role in KEY_ORDER:
            before[role] = await capture(page, frame_ids[role])
        ids = [obj["id"] for _, shapes in before.values() for obj in shapes]
        project = parse_qs(urlsplit(page.url).query)["project"][0]

        async def wait_saved(expected=None):
            for _ in range(100):
                response = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                assert response.ok
                saved = await response.json()
                serial = json.dumps(saved, ensure_ascii=False)
                document = saved.get("document", {}).get("store", {})
                if all(shape in serial for shape in ids) and all(
                    document.get(identifier, {}).get("props", {}).get("text") == text
                    for identifier, text in (expected or {}).items()
                ):
                    return saved
                await page.wait_for_timeout(100)
            raise AssertionError("editable frames and palette text were not saved")

        await wait_saved()
        edited = [next(obj["id"] for obj in before[role][1] if obj.get("text") == "色板")
                  for role in ("A-palette", "B", "C")]
        for label_set in (["A 可编辑色板", "B 可编辑色板", "C 可编辑色板"], ["色板"]*3):
            updates = [{"id": identifier, "text": text} for identifier, text in zip(edited, label_set, strict=True)]
            result = await mcp_commands.submit_command("update_shapes", {"updates": updates}, project)
            assert result["updated"] == edited
            await wait_saved(dict(zip(edited, label_set, strict=True)))
            current_text = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id).props.text)", edited)
            assert current_text == label_set

        reopened = await page.context.new_page()
        await reopened.add_init_script("localStorage.setItem('comfyart.e2e','1')")
        await reopened.goto(urljoin(app_url, f"?project={project}"))
        await reopened.wait_for_function("ids => !!window.__caEditor && ids.every(id => window.__caEditor.getShape(id))",
                                         arg=list(frame_ids.values()), timeout=12000)
        for role in KEY_ORDER:
            raw, objects = await capture(reopened, frame_ids[role])
            initial_raw, initial_objects = before[role]
            assert raw == initial_raw, f"{role} 1x export changed after reopening"
            assert objects == initial_objects, f"{role} editable geometry changed after reopening"
            record = {
                "frame_id": frame_ids[role], "after_reopen_png_sha256": sha256(raw).hexdigest(),
                "before_reopen_png_sha256": sha256(initial_raw).hexdigest(), "editable_objects": objects,
            }
            if role == "A-palette":
                a_chips = [chip["hex"] for chip in specs[0]["swatches"]]
                assert Counter(obj["type"] for obj in objects) == {"ca-text": 6, "ca-shape": 6}
                assert Counter(obj["fill"] for obj in objects if obj["type"] == "ca-shape") == Counter(a_chips+[companion["fill"]])
                with Image.open(BytesIO(raw)) as art:
                    assert art.size == (companion["width"], companion["height"])
                record["pixels"] = [companion["width"], companion["height"]]
            else:
                spec = specs[list("ABC").index(role)]
                assert Counter(obj["type"] for obj in objects) == (
                    {"image": 1} if role == "A" else {"image": 1, "ca-shape": 5, "ca-text": 6}
                )
                if role != "A":
                    assert Counter(obj["fill"] for obj in objects if obj["type"] == "ca-shape") == Counter(
                        chip["hex"] for chip in spec["swatches"]
                    )
                [source] = [obj for obj in objects if obj["type"] == "image"]
                assert (source["x"], source["y"], source["width"], source["height"]) == (0, 0, width, height)
                original_url = urljoin(app_url, source["src"])
                assert urlsplit(original_url).netloc == urlsplit(app_url).netloc
                image_result = await reopened.request.get(original_url, max_redirects=0)
                assert image_result.ok and await image_result.body() == right_raw[role]
                with Image.open(BytesIO(raw)) as artwork, Image.open(BytesIO(right_raw[role])) as original:
                    assert artwork.size == original.size == (width, height)
                    bbox = ImageChops.difference(artwork.convert("RGB"), original.convert("RGB")).getbbox()
                if role == "A":
                    assert bbox is None
                else:
                    l, t, r, b = bbox
                    safe = layout["footer"]
                    assert l >= safe["left"] and t >= safe["top"] and r <= safe["right"] and b <= safe["bottom"]
                record.update(unchanged_source_sha256=spec["sha256"], pixels=[width,height], footer_only_diff=bbox)
            records[role] = record
            if role == "A-palette":
                (output / "a-palette-native.png").write_bytes(raw)
            else:
                (output / f"direction-{role.lower()}-reopened.png").write_bytes(raw)

        thumbnails = reopened.get_by_test_id("ask-option-thumb")
        try:
            await thumbnails.first.wait_for(timeout=4500)
        except PlaywrightTimeoutError:
            observed["picker_rehydrated_after_reopen"] = False
        else:
            observed["picker_rehydrated_after_reopen"] = True
            assert await thumbnails.count() == 3
            picker = reopened.locator(PICKER).filter(has=reopened.get_by_test_id("ask-option-thumb").first)
            assert not await picker.locator(".ca-q__opt[data-on], .ca-q__rec").count()
            assert await picker.locator(".ca-q__submit").is_disabled()
        still_pending = page.locator(PICKER).filter(has=page.get_by_test_id("ask-option-thumb").first)
        assert not await still_pending.locator(".ca-q__opt[data-on], .ca-q__rec").count()
        assert await still_pending.locator(".ca-q__submit").is_disabled()
        observed.update(reopened_project=project, all_frame_exports_byte_equal=True, original_picker_remained_unselected=True)
        (output / "reopened-editable-project.json").write_text(json.dumps(await wait_saved(), ensure_ascii=False, indent=2)+"\n")
        return image

    monkeypatch.setattr(replay, "scripted", with_palette)
    monkeypatch.setattr(Page, "screenshot", screenshot)
    await replay.test_yebai_generated_choice(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    base = json.loads((output / "evidence.json").read_text())
    assert tuple(base["pins"]) == CANDIDATE
    names = {"get_canvas", "create_frame", "update_shapes", "add_shape", "add_text"}
    calls = [entry for entry in base["mcp_http"] if entry["method"] == "tools/call" and entry["tool"] in names]
    counts = Counter(entry["tool"] for entry in calls)
    assert counts == {"get_canvas": 1, "create_frame": 4, "update_shapes": 1, "add_shape": 16, "add_text": 18}
    assert all(not entry["is_error"] and not entry["rpc_error"] for entry in calls)
    assert list(records) == list(KEY_ORDER) and base["verified"] and base["stopped_at"] == "unselected_direction"
    assert len(base["starts"]) == len(base["confirmations"]) == 1 and len(base["rows"]) == 3
    assert base["pending_direction"]["selected"] == [] and base["pending_direction"]["submit_disabled"]
    receipt = {"pin": base["pins"], "boards": records, "public_mcp_calls": counts, **observed,
               "direction_options": base["pending_direction"], "confirmed_simulated_start": 1, "stage_two_quotes": 0,
               "archive_reply_rows": 3, "external_provider_requests": 0, "new_cost_usd": 0}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n")
    make_preview(output, left_raw)


def make_preview(output, originals):
    width = 615
    height = 346
    overview = Image.new("RGB", (1269, 1215), "#F3EFE7")
    draw = ImageDraw.Draw(overview)
    draw.text((16, 15), "Lovart / frozen original", fill="#141D20", font_size=23)
    draw.text((650, 15), "ComfyArt / editable replay after reopening", fill="#141D20", font_size=23)
    for index, role in enumerate("ABC"):
        y = 58 + index * 382
        draw.text((16, y), role, fill="#141D20", font_size=17)
        draw.text((650, y), role, fill="#141D20", font_size=17)
        with Image.open(BytesIO(originals[role])) as left, Image.open(output / f"direction-{role.lower()}-reopened.png") as right:
            overview.paste(left.convert("RGB").resize((width,height), Image.Resampling.LANCZOS), (16,y+23))
            overview.paste(right.convert("RGB").resize((width,height), Image.Resampling.LANCZOS), (650,y+23))
    overview.save(output / "lovart-yebai-editable-preview.jpg", quality=88, optimize=True)
