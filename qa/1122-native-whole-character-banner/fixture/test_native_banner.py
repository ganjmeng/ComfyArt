"""Reopen a complete-character native banner from the same two archive assets in offline Chromium."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin

from PIL import Image, ImageChops
from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


ROOT = Path(__file__).resolve().parent.parent
CASE = json.loads((ROOT / "case.json").read_text())
OUT = Path(os.environ["BANNER_NATIVE_OUT"])
WIDTH, HEIGHT = CASE["pixels"]

CAPTURE = """ids=>Object.fromEntries(ids.map(id=>{
  const e=window.__caEditor,s=e.getShape(id),p=s.props,a=p.assetId && e.getAsset(p.assetId);
  return [id,{id,type:s.type,parent:s.parentId,opacity:s.opacity,x:s.x,y:s.y,w:p.w,h:s.type==='ca-text'?undefined:p.h,
    text:p.text,font:p.font,size:p.size,weight:p.weight,letter:p.letter,fillType:p.fillType,
    stops:p.stops,angle:p.angle,fill:p.fill,crop:p.crop,
    asset:a?{id:a.id,url:a.props.src,w:a.props.w,h:a.props.h}:null}];
}))"""


def digest(data):
    return sha256(data).hexdigest()


def normalized_crop(source):
    left, top, right, bottom = source["crop_px"]
    width, height = source["pixels"]
    return dict(left=left / width, top=top / height, right=right / width, bottom=bottom / height)


def text_ink_bounds(diff, area, threshold=12):
    region = diff.crop(area)
    channels = region.split()
    above_threshold = ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2]).point(
        lambda value: 255 if value >= threshold else 0,
    )
    local = above_threshold.getbbox()
    assert local is not None
    return [local[0] + area[0], local[1] + area[1], local[2] + area[0], local[3] + area[1]]


async def test_banner_native_reopen_from_paid_sources(app_url, mock_ws, ws_forward):
    assert os.environ.get("GATE") == "1" and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == CASE["pins"]
    sources = CASE["sources"]
    raw = {role: Path(os.environ[f"BANNER_{role.upper()}"]).read_bytes() for role in sources}
    geometry = {}
    for role, source in sources.items():
        assert digest(raw[role]) == source["sha256"]
        with Image.open(BytesIO(raw[role])) as im:
            assert im.format == "PNG" and list(im.size) == source["pixels"]
            if role == "anchor":
                assert im.mode == "RGBA"
                alpha = im.getchannel("A")
                left, top, right, bottom = source["crop_px"]
                x, y, width, height = source["placement"]
                scale = width / (right - left)
                assert scale == height / (bottom - top)
                bbox = alpha.getbbox()
                assert left <= bbox[0] < bbox[2] <= right and top <= bbox[1] < bbox[3] <= bottom
                count = sum(alpha.histogram()[1:])
                assert count == sum(alpha.crop((left, top, right, bottom)).histogram()[1:]) == source["nonzero_alpha"]
                tip_x, tip_y = source["tip_probe_px"]
                assert alpha.getpixel((tip_x, tip_y)) > 0
                tip = [round(x + (tip_x - left) * scale, 2), round(y + (tip_y - top) * scale, 2)]
                geometry = {"scale": scale, "source_alpha_bbox_xyxy": bbox, "source_alpha_pixels_included": count,
                            "source_alpha_pixels_omitted": 0, "tip_source_xy": [tip_x, tip_y], "tip_artboard_xy": tip,
                            "tip_bottom_margin_px": round(HEIGHT - tip[1], 2)}
        left, top, right, bottom = source["crop_px"]
        _, _, width, height = source["placement"]
        assert abs((right - left) / (bottom - top) - width / height) < 0.00001

    write_settings(**{"enable-mcp": True})
    counts = Counter()
    blocked = []
    report = {"verified": False, "scope": CASE["scope"], "pins": CASE["pins"], "review": CASE["review"]}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1512, "height": 960}, locale="en-US", service_workers="block", accept_downloads=True,
        )

        async def no_media(route):
            if route.request.method == "POST" and "/wavespeed/run" in route.request.url:
                blocked.append("unexpected supplier route")
                return await route.abort()
            await route.continue_()

        await context.route("**/*", no_media)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url + "?project=xingqiong-native-banner&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            project, _ = await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files([
                {"name": f"archived-paid-xingqiong-{role}.png", "mimeType": "image/png", "buffer": data}
                for role, data in raw.items()
            ])
            await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').length===2""")
            image_ids = await page.evaluate("()=>window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>s.id)")
            archived = {}
            for identity, shape in (await page.evaluate(CAPTURE, image_ids)).items():
                asset = shape["asset"]
                file = await page.request.get(urljoin(app_url, asset["url"]))
                assert file.ok
                [role] = [role for role, data in raw.items() if data == await file.body()]
                archived[role] = (identity, asset)
            assert archived.keys() == sources.keys()
            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")

            async def tool(name, args):
                assert name in {"create_frame", "place_image", "add_shape", "add_text", "update_shapes", "focus", "export_artboard"}
                counts[name] += 1
                reply = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": sum(counts.values()), "method": "tools/call", "params": {"name": name, "arguments": args},
                }, timeout=38000)
                assert reply.ok
                payload = await reply.json()
                result = payload.get("result") or {}
                assert result.get("content") and not result.get("isError"), (name, payload)
                [item] = [entry for entry in result["content"] if entry["type"] == "text"]
                return json.loads(item["text"])

            board = (await tool("create_frame", {"name": "星穹剑姬 · 全身横幅试排", "x": 1080, "y": 0, "width": WIDTH, "height": HEIGHT}))["id"]

            async def place(role):
                source = sources[role]
                destination = dict(zip(("x", "y", "width", "height"), source["placement"], strict=True))
                return (await tool("place_image", {
                    "id": archived[role][0], "frame": board, "crop": normalized_crop(source), **destination,
                }))["id"]

            async def shape(kind, x, y, width, height, fill):
                return (await tool("add_shape", {
                    "frame": board, "kind": kind, "x": x, "y": y, "width": width, "height": height, "fill": fill,
                }))["id"]

            async def gradient(identity, kind, angle, stops):
                await page.evaluate("""([id,kind,angle,stops])=>{
                    window.__caEditor.updateShape({id,type:'ca-shape',props:{fillType:kind,angle,
                          stops:stops.map(([offset,color])=>({offset,color}))}});
                }""", [identity, kind, angle, stops])

            async def export():
                info = await tool("export_artboard", {"id": board, "width": WIDTH, "height": HEIGHT, "background": False})
                assert info["id"] == board and [info["width"], info["height"]] == [WIDTH, HEIGHT]
                file = await page.request.get(urljoin(app_url, info["url"]))
                data = await file.body()
                assert file.ok and digest(data) == info["sha256"]
                with Image.open(BytesIO(data)) as im:
                    assert im.format == "PNG" and im.size == (WIDTH, HEIGHT)
                    im.verify()
                return info, data

            background = await place("splash")
            tone = await shape("rect", 0, 0, WIDTH, HEIGHT, "#0c081a")
            await gradient(tone, "linear", 0, [
                [0, "#0a0719ed"], [0.30, "#110b25c4"], [0.52, "#21143860"],
                [0.72, "#20113130"], [1, "#0e0a2240"],
            ])
            halo = await shape("ellipse", 1005, -160, 1080, 1150, "#675399")
            await gradient(halo, "radial", 0, [[0, "#a080c77c"], [0.50, "#7061a345"], [1, "#51377800"]])
            floor = await shape("rect", 0, 942, WIDTH, 210, "#110e27")
            await gradient(floor, "linear", 90, [[0, "#120d2300"], [0.57, "#100c233c"], [1, "#100a21b7"]])
            actor = await place("anchor")
            rule = await shape("rect", 121, 574, 639, 2, "#a88d66")
            accent = await shape("rect", 123, 574, 118, 3, "#f1d7a5")
            _, before_type = await export()

            text_ids = []
            for words in CASE["copy"]:
                args = {key: value for key, value in words.items() if key != "letter"}
                identity = (await tool("add_text", {"frame": board, "align": "left", **args}))["id"]
                text_ids.append(identity)
                await page.evaluate("""([id,letter]) => {
                    window.__caEditor.updateShape({id,type:'ca-text',props:{letter,line:1.13,weight:700}});
                }""",
                                    [identity, words["letter"]])
            await page.evaluate("() => document.fonts.ready")
            info, png = await export()
            with Image.open(BytesIO(before_type)) as before, Image.open(BytesIO(png)) as after:
                before_rgb = before.convert("RGB")
                after_rgb = after.convert("RGB")
                diff = ImageChops.difference(before_rgb, after_rgb)
                headline = text_ink_bounds(diff, (0, 280, 940, 573))
                subline = text_ink_bounds(diff, (0, 585, 940, 770))
                assert diff.crop((950, 0, WIDTH, HEIGHT)).getbbox() is None
                thumb_diff = ImageChops.difference(
                    before_rgb.resize((400, 225), Image.Resampling.LANCZOS),
                    after_rgb.resize((400, 225), Image.Resampling.LANCZOS),
                )
                at_400_headline = text_ink_bounds(thumb_diff, (0, 53, 184, 112))
                at_400_subtitle = text_ink_bounds(thumb_diff, (0, 114, 184, 151))
                assert at_400_headline[3] - at_400_headline[1] >= 25
                assert at_400_subtitle[3] - at_400_subtitle[1] >= 8
            # Isolate the actual rendered figure. This detects a tip still masked by a layer or cut by export.
            set_opacity = "([id,opacity])=>{window.__caEditor.updateShape({id,type:'image',opacity});}"
            await page.evaluate(set_opacity, [actor, 0])
            _, without_actor = await export()
            await page.evaluate(set_opacity, [actor, 1])
            _, restored_actor = await export()
            assert restored_actor == png
            with Image.open(BytesIO(without_actor)) as backdrop, Image.open(BytesIO(png)) as full:
                actor_diff = ImageChops.difference(backdrop.convert("RGB"), full.convert("RGB"))
                box = actor_diff.getbbox()
                assert box is not None and box[0] > 1000 and box[1] > 0 and box[2] < WIDTH and box[3] < HEIGHT
                x, y = map(round, geometry["tip_artboard_xy"])
                tip_region = actor_diff.crop((x - 5, y - 5, x + 6, y + 6))
                peak = max(channel[1] for channel in tip_region.getextrema())
                assert peak >= 15, (geometry, peak)
                geometry.update(rendered_figure_bbox_xyxy=box, rendered_tip_peak_channel_difference=peak)
            (OUT / "xingqiong-whole-character-2048x1152.png").write_bytes(png)

            tracked = [*image_ids, board, background, tone, halo, actor, floor, rule, accent, *text_ids]
            state = await page.evaluate(CAPTURE, tracked)
            assert state[background]["asset"] == archived["splash"][1] and state[actor]["asset"] == archived["anchor"][1]
            assert [state[identity]["text"] for identity in text_ids] == [row["text"] for row in CASE["copy"]]
            assert all(state[identity]["parent"] == board and state[identity]["weight"] == 700 for identity in text_ids)
            title = CASE["copy"][0]["text"]
            await tool("update_shapes", {"updates": [{"id": text_ids[0], "text": f"{title} 试排"}]})
            assert (await page.evaluate(CAPTURE, text_ids))[text_ids[0]]["text"] == f"{title} 试排"
            await tool("update_shapes", {"updates": [{"id": text_ids[0], "text": title}]})
            assert await page.evaluate(CAPTURE, tracked) == state

            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(80):
                response = await page.request.get(backend)
                saved = await response.json() if response.ok else {}
                saved_shapes = (saved.get("document") or {}).get("store", {})
                if all(identity in saved_shapes for identity in tracked) and saved_shapes[text_ids[0]]["props"]["text"] == title:
                    break
                await page.wait_for_timeout(150)
            else:
                raise AssertionError("native artboard and layers were not persisted")
            (OUT / "project-snapshot.json").write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n")
            opened = await page.request.put(urljoin(app_url, "/api/comfyart/projects/xingqiong-banner-reloaded"),
                                            data={"snapshot": saved, "name": "星穹剑姬 · 全身横幅试排", "covers": []})
            assert opened.ok
            await page.goto(app_url + "?project=xingqiong-banner-reloaded")
            await page.wait_for_function("ids => ids.every(id=>window.__caEditor?.getShape(id))", arg=tracked, timeout=18000)
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=16000)
            assert await page.evaluate(CAPTURE, tracked) == state
            for role, (_, asset) in archived.items():
                snapshot_file = await page.request.get(urljoin(app_url, asset["url"]))
                assert snapshot_file.ok and await snapshot_file.body() == raw[role]
            await page.evaluate("""id=>{const editor=window.__caEditor;editor.select(id);
                    editor.zoomToSelection({animation:{duration:0}});}""", board)
            await page.wait_for_function("""ids=>ids.every(id=>{
                const picture=document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
                return picture?.complete&&picture.naturalWidth>0;
            })""", arg=[background, actor], timeout=14000)
            await page.evaluate("() => document.fonts.ready")
            await page.screenshot(path=OUT / "native-banner-reopened.png")
            await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="Export options")
            await dialog.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as request:
                await dialog.get_by_role("button", name="Export", exact=True).click()
            file = await (await request.value).path()
            assert file and file.read_bytes() == png
            assert not blocked and not mock_ws["quotes"] and not mock_ws["submits"]
            report.update(verified=True, source_bytes_after_reopen={role: digest(data) for role, data in raw.items()},
                          native_delivery=info, native_byte_equal_after_reopened_1x=True,
                          editable_text=[state[identity] for identity in text_ids],
                          typography_bounds={"headline": headline, "subtitle": subline},
                          typography_bounds_400={"headline": at_400_headline, "subtitle": at_400_subtitle},
                          title_edit_and_restore_verified=True, hero_unchanged_by_text=True,
                          full_character_geometry=geometry, actor_restoration_byte_equal=True,
                          supplier_quotes=0, supplier_submits=0, supplier_fees_usd="0")
        finally:
            report.update(tool_calls=counts, blocked=blocked)
            (OUT / "evidence.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            if not report["verified"]:
                await page.screenshot(path=OUT / "diagnostic.png", timeout=5000)
            await browser.close()
