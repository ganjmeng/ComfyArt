"""Restore four exact historical SONA PNGs on independent native artboards."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

OUT = Path(os.environ["SONA_OUT"])
LEFT = Path(os.environ["SONA_LEFT"])
FIRST = Path(os.environ["SONA_FIRST_PAID"])
REPAIR = Path(os.environ["SONA_REPAIR_PAID"])
CASE = json.loads(Path(__file__).with_name("CONTRACT.json").read_text())
PROJECT = "sona-editable-suite-qa"


def load_json(path):
    return json.loads(path.read_text())


def source_file(role):
    return (REPAIR if role["right_paid_stage"] == "repaired" else FIRST) / role["right"]


def png_proof(path):
    with Image.open(path) as image:
        assert image.format == "PNG"
        dimensions = list(image.size)
        image.verify()
    return {"sha256": sha256(path.read_bytes()).hexdigest(), "dimensions": dimensions}


def test_historical_source_and_receipts():
    first = load_json(FIRST / "provider-originals.json")
    first_receipt = load_json(FIRST / "evidence.json")
    repaired = load_json(REPAIR / "provider-original.json")
    repair_receipt = load_json(REPAIR / "evidence.json")
    anchor = CASE["roles"][0]["right_sha256"]

    assert load_json(FIRST / "review-stage-2.json")["anchor_sha256"] == anchor
    for stage, receipt in (("first", first_receipt), ("repair", repair_receipt)):
        assert sha256(receipt["brief"].encode()).hexdigest() == CASE["historical_brief_sha256"][stage]
    assert repair_receipt["confirmed_current_cells"] == [
        "铝镁合金 / Al-Mg alloy", "360° 全向 / Omnidirectional", "24 小时 / 24 hours",
    ]
    answers = first_receipt["intake_answer"]["answers"]
    assert {key: item["selected"][0] for key, item in answers.items()} == CASE["choice"]
    assert repair_receipt["supplier_uploads"] == repair_receipt["supplier_submits"] == 1
    assert repair_receipt["reference"]["sha256"] == anchor
    assert str(first_receipt["wallet_delta_usd"]) == "0.4005"
    assert str(repair_receipt["wallet_delta_usd"]) == "0.1035"
    assert png_proof(FIRST / first["specifications"]["file"])["sha256"] == CASE["retained_counterexample_sha256"]
    assert first["specifications"]["sha256"] == CASE["retained_counterexample_sha256"]
    for role in CASE["roles"]:
        for side, path in (("left", LEFT / role["left"]), ("right", source_file(role))):
            assert png_proof(path) == {
                "sha256": role[f"{side}_sha256"], "dimensions": role[f"{side}_pixels"],
            }
        right = repaired if role["right_paid_stage"] == "repaired" else first[role["id"]]
        assert right["sha256"] == role["right_sha256"]
        assert right["pixels"] == role["right_pixels"]
        task = repair_receipt["supplier_task"] if role["right_paid_stage"] == "repaired" else first_receipt["supplier_tasks"][role["id"]]
        assert task == role["right_task"]


async def test_native_artboards_keep_paid_bytes_and_editable_layers(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    async with async_playwright() as manager:
        browser = await manager.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1540, "height": 1080},
                                            locale="en-US", reduced_motion="reduce", service_workers="block")
        blocked = []
        async def restrict(route):
            blocked.append(urlsplit(route.request.url).hostname)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), restrict)
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        page_errors = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        await page.add_init_script("""
            localStorage.setItem('comfyart.lang','en');
            localStorage.setItem('comfyart.theme','dark');
            localStorage.setItem('comfyart.e2e','1');
        """)
        await page.goto(app_url + f"?project={PROJECT}&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        project, _ = await _bind_open_project(page)
        calls = []

        async def tool(name, arguments):
            calls.append(name)
            response = await page.request.post(urljoin(app_url, f"/api/comfyart/mcp?project={project}"), data={
                "jsonrpc": "2.0", "id": len(calls), "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })
            assert response.ok
            reply = await response.json()
            assert "error" not in reply, reply
            result = reply["result"]
            assert not result.get("isError"), result
            [content] = result["content"]
            return json.loads(content["text"])

        async def scene():
            return {shape["id"]: shape for shape in (await tool("get_canvas", {}))["shapes"]}

        async def verify_asset(shape, role):
            media = urljoin(app_url, shape["url"])
            assert urlsplit(media).netloc == urlsplit(app_url).netloc
            response = await page.request.get(media, max_redirects=0)
            assert response.ok
            assert sha256(await response.body()).hexdigest() == role["right_sha256"]
            assert shape["pixels"] == "x".join(map(str, role["right_pixels"]))

        input_picker = page.locator("input[type=file][accept*=image]").first
        frame_ids, records = [], []
        for role in CASE["roles"]:
            before = set(await scene())
            await input_picker.set_input_files(source_file(role))
            await expect(page.locator(".tl-image")).to_have_count(len(records) + 1, timeout=10000)
            [asset] = [shape for key, shape in (await scene()).items() if key not in before and shape["type"] == "image"]
            await verify_asset(asset, role)
            x, y = role["origin"]
            display_width = 800
            original_width, original_height = role["right_pixels"]
            display_height = round(display_width * original_height / original_width)
            frame = (await tool("create_frame", {
                "name": role["title"], "x": x, "y": y, "width": 832, "height": display_height + 108,
            }))["id"]
            frame_ids.append(frame)
            await tool("update_shapes", {"updates": [{
                "id": asset["id"], "frame": frame, "x": x + 16, "y": y + 16,
                "width": display_width, "height": display_height,
            }]})
            label_y = display_height + 24
            label = (await tool("add_shape", {
                "frame": frame, "kind": "rect", "x": 16, "y": label_y, "width": 800, "height": 72,
                "fill": "#e8edf1",
            }))["id"]
            editable = []
            for text, offset, size, color in (
                (role["title"], 31, 27, "#172333"),
                (role["caption"], 64, 21, "#465468"),
            ):
                editable.append((await tool("add_text", {
                    "frame": frame, "x": 32, "y": display_height + offset, "width": 768,
                    "font_size": size, "color": color, "text": text,
                }))["id"])
            records.append({"role": role["id"], "frame": frame, "image": asset["id"],
                            "label": label, "label_geometry": [x + 16, y + label_y, 800, 72],
                            "text": editable, "image_geometry": [x + 16, y + 16, display_width, display_height],
                            "source_sha256": role["right_sha256"]})

        initial = await scene()
        for row, role in zip(records, CASE["roles"], strict=True):
            assert initial[row["frame"]]["type"] == "frame"
            assert "frame" not in initial[row["frame"]]
            image_shape = initial[row["image"]]
            assert image_shape["frame"] == row["frame"]
            assert [image_shape[key] for key in ("x", "y", "width", "height")] == row["image_geometry"]
            label = initial[row["label"]]
            assert label["type"] == "ca-shape" and label["frame"] == row["frame"]
            assert [label[key] for key in ("x", "y", "width", "height")] == row["label_geometry"]
            assert label["y"] >= image_shape["y"] + image_shape["height"] + 8
            for shape_id, content in zip(row["text"], (role["title"], role["caption"]), strict=True):
                assert initial[shape_id]["type"] == "ca-text"
                assert initial[shape_id]["name"] == content and initial[shape_id]["frame"] == row["frame"]

        hero = records[1]
        hero_x, hero_y = CASE["roles"][1]["origin"]
        updated_caption = CASE["roles"][1]["caption"] + " · QA edit"
        await tool("update_shapes", {"updates": [
            {"id": hero["frame"], "x": hero_x + 252, "y": hero_y + 58},
            {"id": hero["text"][1], "text": updated_caption},
        ]})
        modified = await scene()
        assert modified[hero["image"]]["x"] == initial[hero["image"]]["x"] + 252
        assert modified[hero["image"]]["y"] == initial[hero["image"]]["y"] + 58
        assert modified[hero["text"][1]]["name"] == updated_caption
        for other in (records[0], records[2], records[3]):
            for key in (other["frame"], other["image"], other["label"], *other["text"]):
                assert modified[key] == initial[key], key

        ids = [shape_id for row in records for shape_id in (row["frame"], row["image"], row["label"], *row["text"])]
        project_path = urljoin(app_url, f"/api/comfyart/projects/{project}")
        async def saved_scene(caption):
            for _ in range(100):
                response = await page.request.get(project_path)
                if response.ok:
                    snapshot = await response.json()
                    store = snapshot.get("document", {}).get("store", {})
                    if all(key in store for key in ids) and store[hero["text"][1]]["props"]["text"] == caption:
                        return snapshot
                await page.wait_for_timeout(100)
            raise AssertionError("Native autosave did not persist all layers and the exact editable caption")

        await saved_scene(updated_caption)
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f"?project={project}")
        try:
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=ids, timeout=7000)
        except BrowserTimeout:
            response = await page.request.get(project_path)
            persisted = (await response.json()).get("document", {}).get("store", {})
            evidence = {
                "saved_shape_count": sum(key in persisted for key in ids),
                "live_shape_count": await page.evaluate(
                    "ids => ids.filter(id => window.__caEditor?.getShape(id)).length", ids,
                ),
                "alerts": await page.locator(".ca-toast,[role=alert]").all_inner_texts(),
                "page_errors": page_errors,
            }
            (OUT / "reopen-observation.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
            raise
        await _bind_open_project(page)
        reopened = await scene()

        def stable(shape):
            # The native measured text height is briefly zero after updating its contents.
            return {key: value for key, value in shape.items()
                    if shape["type"] != "ca-text" or key != "height"}

        for key in ids:
            assert stable(reopened[key]) == stable(modified[key]), key
            if reopened[key]["type"] == "ca-text":
                assert reopened[key]["height"] > 0
        for row, role in zip(records, CASE["roles"], strict=True):
            await verify_asset(reopened[row["image"]], role)

        await tool("update_shapes", {"updates": [
            {"id": hero["frame"], "x": hero_x, "y": hero_y},
            {"id": hero["text"][1], "text": CASE["roles"][1]["caption"]},
        ]})
        restored = await scene()
        assert all(stable(restored[key]) == stable(initial[key]) for key in ids)
        restored_snapshot = await saved_scene(CASE["roles"][1]["caption"])
        restored_records = restored_snapshot["document"]["store"]
        for row in records:
            assert restored_records[row["label"]]["props"]["fill"] == "#e8edf1"
            assert [restored_records[key]["props"]["color"] for key in row["text"]] == ["#172333", "#465468"]
        (OUT / "project-snapshot.json").write_text(json.dumps(restored_snapshot, ensure_ascii=False, indent=2) + "\n")
        await tool("focus", {"ids": frame_ids})
        await page.wait_for_timeout(450)
        await page.evaluate("() => { window.__caEditor.selectNone(); }")
        assert await page.locator("html").get_attribute("data-theme") == "dark"
        await page.screenshot(path=OUT / "native-four-artboards.jpg", type="jpeg", quality=82, animations="disabled")
        assert not mock_ws["quotes"] and not mock_ws["submits"]
        assert not blocked
        receipt = {
            "pins": json.loads(os.environ["SONA_PINS"]), "four_originals": records,
            "top_level_frames": len(frame_ids), "separate_editable_text_layers": 2 * len(frame_ids),
            "separate_label_backplates": len(frame_ids), "preview_theme": "dark",
            "label_background": "#e8edf1", "label_text_colors": ["#172333", "#465468"],
            "independent_frame_move_verified": True, "edit_survived_reopen": True,
            "paid_pngs_verified_before_and_after_reopen": True, "initial_layout_restored": True,
            "supplier_quotes": 0, "supplier_submits": 0, "provider_fees_usd": 0,
            "blocked_external_requests": blocked, "tool_calls": calls,
        }
        (OUT / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
