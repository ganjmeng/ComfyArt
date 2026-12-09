"""Try one editable two-line role treatment on the pinned real LinkedIn C artboard."""

from base64 import b64decode
from collections import Counter
from hashlib import sha256
import json
from itertools import groupby
from math import ceil, floor
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import urljoin

from PIL import Image, ImageChops, ImageDraw, ImageFont
from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_linkedin_c_crop import (
    ARCHIVE, CANVAS, CONFIG, CROP_SIZE, DELIVERY, GET_STATE, GRID, OUT, checked, equal_pixels, picture,
)
from test_skill_e2e_portrait_studio import ws_forward


PROJECT = "review-linkedin-c-two-line-role"
BEFORE_ROLE = "Product Lead · AI Creative Tools"
ROLE_TEXT = "Product Lead\n· AI Creative Tools"
ROLE_SIZE = 50
PLAN = json.loads(Path(__file__).with_name("role-plans.json").read_text())[os.environ["LINKEDIN_ROLE_PHASE"]]
ROLE_TOP = PLAN["role_top"]
ROLE_SAFE_BOX = (750, 30, 1303, 155)
WIDTHS = {320: 95, 390: 116}
OFFSETS = (0, 252)
THRESHOLD = 16
GOLD_SHA = "54aff8f95b05ab97ecd3e7072c4c0a0a473821e1c08fdc0708c7d6163a55a78c"
TAGLINE = "Turning AI ideas into\nshipped product growth"
NAME = "Alex Chen"
DOM_WORDS = """id => {
    const editor = window.__caEditor;
    const shape = editor.getShape(id);
    const box = document.querySelector(`[data-shape-id="${CSS.escape(id)}"] .ca-text__box`);
    const node = box.firstChild;
    const head = box.getBoundingClientRect();
    const zoom = head.width / shape.props.w;
    return Array.from(node.data.matchAll(/[A-Za-z]+/g), token => {
      const range = document.createRange();
      range.setStart(node, token.index);
      range.setEnd(node, token.index + token[0].length);
      const r = range.getBoundingClientRect();
      return [token[0], [shape.x + (r.left-head.left)/zoom, shape.y + (r.top-head.top)/zoom,
                         shape.x + (r.right-head.left)/zoom, shape.y + (r.bottom-head.top)/zoom]];
    });
}"""


def mask(before, after):
    r, g, b = ImageChops.difference(before.convert("RGB"), after.convert("RGB")).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def require_local_change(delta, box):
    outside = delta.copy()
    outside.paste(0, box)
    assert outside.getbbox() is None
    assert delta.getbbox() is not None
    return delta.size[0] * delta.size[1] - delta.histogram()[0]


def word_inventory(image_delta, words, offset=0, width=CANVAS[0], height=CANVAS[1]):
    crop_scale = 1.0 if width == CANVAS[0] else width / CROP_SIZE[0]
    yscale = height / CANVAS[1]
    sample = {}
    for word, (x1, y1, x2, y2) in words.items():
        left = max(0, floor((x1-offset)*crop_scale)-1)
        top = max(0, floor(y1*yscale)-1)
        right = min(width, ceil((x2-offset)*crop_scale)+1)
        bottom = min(height, ceil(y2*yscale)+1)
        bbox = image_delta.crop((left, top, right, bottom)).point(
            lambda i: 255 if i >= THRESHOLD else 0
        ).getbbox()
        assert bbox is not None, (word, (left, top, right, bottom))
        sample[word] = {"ink_height": bbox[3]-bbox[1],
                        "box": [left+bbox[0], top+bbox[1], left+bbox[2], top+bbox[3]]}
    return sample


def sim(image, offset, width, height, cover=False):
    view = image.crop((offset, 0, offset+CROP_SIZE[0], CROP_SIZE[1]))
    if cover:
        x1, y1, x2, y2 = CONFIG["viewport_avatar_reservation"]
        ImageDraw.Draw(view).rectangle((x1,y1,x2-1,y2-1), fill="#566c85")
    return view.resize((width,height), Image.Resampling.LANCZOS)


def compare_sheet(before, after, stats, accepted):
    sheet = Image.new("RGB", (835, 384), "#eff3f7")
    label = ImageFont.truetype("DejaVuSans.ttf", 13)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
    draw = ImageDraw.Draw(sheet)
    draw.text((19, 12), "LinkedIn C · one editable role · actual 320 / 390px", font=title, fill="#183451")
    for col, (headline, captures) in enumerate((("Archived unified left edge", before), ("Two-line role candidate", after))):
        x = 20+col*415
        draw.text((x, 52), headline, font=label, fill="#2c485f")
        for width, y in ((320, 91), (390, 231)):
            draw.text((x, y-17), f"{width}px · native MCP x252 crop, unmasked", font=label, fill="#2c485f")
            sheet.paste(picture(captures[(252,width)], "RGB"), (x,y))
    value = min(a["ink_height"] for a in stats["mcp_after"]["320"]["252"].values())
    status = "meets size proof" if accepted else "below size target"
    draw.text((20, 360), f"320px smallest role word: {value}px · {status}. Right direction still unselected.",
              font=label, fill="#405770")
    sheet.save(OUT / "linkedin-role-320-390-before-after.jpg", quality=90, optimize=True, subsampling=0)


async def test_editable_role_at_320_and_390(app_url, mock_ws, ws_forward, monkeypatch):
    from ComfyArt.api import wavespeed

    async def reject_supplier_upload(*args, **kwargs):
        raise AssertionError("No supplier upload is authorized for the local role review.")

    monkeypatch.setattr(wavespeed, "_upload", reject_supplier_upload)
    assert os.environ["GATE"] == "1"
    assert check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines() == PLAN["pins"]
    original = checked(ARCHIVE / "qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png",
                       "paid_direction_board_sha256", (2048,1536))
    archived = checked(GRID / "direction-c-viewport-grid.png", "artboard_sha256", CANVAS)
    historical = json.loads(checked(GRID / "receipt.json", "historical_receipt_sha256"))
    assert historical["right_direction_answer"] is None and not historical["final_delivery_accepted"]
    hist_glyphs = historical["candidate_actual_ink"]["glyphs"]
    snapshot = json.loads(checked(GRID / "project-snapshot.json", "snapshot_sha256"))
    store = snapshot["document"]["store"]
    [frame] = [k for k,s in store.items() if s.get("type")=="frame"]
    [role] = [k for k,s in store.items() if s.get("props", {}).get("text")==BEFORE_ROLE]
    [asset] = [s for s in store.values() if s.get("typeName")=="asset"]
    asset_url = urljoin(app_url, asset["props"]["src"])
    tracked = [frame, *[k for k,s in store.items() if s.get("parentId")==frame]]
    assert " ".join(ROLE_TEXT.split()) == BEFORE_ROLE
    assert store[role]["type"]=="ca-text" and store[role]["x"]==750
    store[frame]["meta"].pop("exported")
    write_settings(**{"enable-mcp": True})
    calls = Counter()
    async with async_playwright() as runtime:
        browser = await runtime.chromium.launch()
        async def fresh_context():
            context = await browser.new_context(viewport={"width":1472,"height":900},device_scale_factor=2,
                                                locale="en-US",service_workers="block",accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket:ws_forward.append(socket))
            return context

        context = await fresh_context()

        try:
            uploaded = await context.request.post(urljoin(app_url,"/api/upload/image"), multipart={
                "image":{"name":"archived-paid-board.png","mimeType":"image/png","buffer":original},
                "subfolder":"comfyart","type":"input"})
            assert uploaded.ok and await (await context.request.get(asset_url)).body()==original
            backend = urljoin(app_url,f"/api/comfyart/projects/{PROJECT}")
            assert (await context.request.put(backend,data={"snapshot":snapshot,"name":"Editable LinkedIn C · role review"})).ok

            async def open_editor():
                page = await context.new_page()
                await page.goto(f"{app_url}?project={PROJECT}")
                await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",arg=tracked)
                await page.locator(".lm-loader").wait_for(state="hidden")
                await _bind_open_project(page)
                await page.evaluate("() => document.fonts.ready")
                return page

            page = await open_editor()
            endpoint = urljoin(app_url,f"/api/comfyart/mcp?project={PROJECT}")

            async def call(name,args):
                assert name in {"view_canvas","update_shapes","export_artboard","focus"}
                calls[name] += 1
                response = await page.request.post(endpoint,data={"jsonrpc":"2.0","id":sum(calls.values()),
                    "method":"tools/call","params":{"name":name,"arguments":args}},timeout=35000)
                assert response.ok
                result=(await response.json())["result"]
                assert not result.get("isError"), result
                meta=json.loads(next(c["text"] for c in result["content"] if c["type"]=="text"))
                if name!="view_canvas":
                    return meta
                [b]=[c for c in result["content"] if c["type"]=="image"]
                assert b["mimeType"]=="image/png"
                return meta,b64decode(b["data"],validate=True)

            async def preview(x,wide,limit,h):
                c={"x":x,"y":0,"width":wide,"height":CANVAS[1]}
                meta,raw=await call("view_canvas",{"ids":[frame],"crop":c,"max_px":limit})
                assert (meta["width"],meta["height"]) == (limit,h)
                assert meta["crop"]==c and (meta["source_width"],meta["source_height"])==CANVAS
                return raw

            async def full():
                return await preview(0,CANVAS[0],CANVAS[0],CANVAS[1])

            async def mobile():
                return {(x,w):await preview(x,CROP_SIZE[0],w,h) for x in OFFSETS for w,h in WIDTHS.items()}

            async def change(**fields):
                result=await call("update_shapes",{"updates":[{"id":role,**fields}]})
                assert result["updated"]==[role]

            async def words():
                await page.locator(f'[data-shape-id="{role}"] .ca-text__box').wait_for()
                measure=dict(await page.evaluate(DOM_WORDS,role))
                assert list(measure)==["Product","Lead","AI","Creative","Tools"]
                return measure

            await call("focus",{"ids":[frame]})
            state_before = await page.evaluate(GET_STATE,tracked)
            before_words=await words()
            before_full=await full()
            equal_pixels(picture(before_full),picture(archived))
            before=await mobile()
            await change(opacity=0)
            blank_full=await full()
            blank=await mobile()
            await change(opacity=1,text=ROLE_TEXT,font_size=ROLE_SIZE,y=CONFIG["canvas_origin"][1]+ROLE_TOP)
            await page.wait_for_function("([id,s]) => document.querySelector(`[data-shape-id='${id}'] .ca-text__box`)?.textContent === s",
                                         arg=[role,ROLE_TEXT])
            after_words=await words()
            state_after=await page.evaluate(GET_STATE,tracked)
            assert [k for k in tracked if state_before[k]!=state_after[k]]==[role]
            role_before,role_after=state_before[role],state_after[role]
            assert role_before["x"]==role_after["x"] and role_before["parent"]==role_after["parent"]
            assert role_after["y"]==ROLE_TOP
            assert {k for k,v in role_after["props"].items() if v!=role_before["props"].get(k)}=={"size","text"}
            after_full=await full()
            after=await mobile()
            bg,old,new=(picture(raw) for raw in (blank_full,before_full,after_full))
            assert await page.evaluate(DELIVERY,frame) is None
            old_ink = mask(bg,old)
            new_ink = mask(bg,new)
            changed = mask(old,new)
            diff_count=require_local_change(changed,ROLE_SAFE_BOX)
            require_local_change(new_ink,ROLE_SAFE_BOX)
            require_local_change(old_ink,ROLE_SAFE_BOX)
            assert new_ink.getbbox()[3] < hist_glyphs[1]["ink_bbox"][1]
            assert new_ink.getbbox()[2] <= CROP_SIZE[0]
            assert all(masked.getbbox() is None for masked in ImageChops.difference(old,new).crop(
                CONFIG["viewport_avatar_reservation"]).split())

            # All 253 source offsets are independently checked against the fixed
            # crop-local reservation. Other text boxes retain their audited pixels.
            non_role=[tuple(g["ink_bbox"]) for g in hist_glyphs[1:]]
            leftmost=min(new_ink.getbbox()[0],*[b[0] for b in non_role])
            rightmost=max(new_ink.getbbox()[2],*[b[2] for b in non_role])
            avatar_pass=0
            ax,ay,ar,ab=CONFIG["viewport_avatar_reservation"]
            scan_results={str(w):{} for w in WIDTHS}
            for x in range(CANVAS[0]-CROP_SIZE[0]+1):
                reservation=(x+ax,ay,x+ar,ab)
                unaffected=all(b[2] <= reservation[0] or b[0] >= reservation[2]
                               or b[3] <= ay or b[1] >= ab for b in non_role)
                assert x<=leftmost and rightmost<=x+CROP_SIZE[0]
                assert unaffected and new_ink.crop(reservation).getbbox() is None
                avatar_pass += 1
                for w,h in WIDTHS.items():
                    delta=mask(sim(bg,x,w,h,True),sim(new,x,w,h,True))
                    scan_results[str(w)][str(x)]=word_inventory(delta,after_words,x,w,h)

            stats={"mcp_before":{},"mcp_after":{},"crop_and_mask_min_by_word":{},"crop_below_10_offsets_by_word":{}}
            for reaction,captures,boxes in (("mcp_before",before,before_words),("mcp_after",after,after_words)):
                for w,h in WIDTHS.items():
                    stats[reaction][str(w)]={str(x):word_inventory(mask(picture(blank[(x,w)]),
                                                                      picture(captures[(x,w)])),
                                                                  boxes,x,w,h)
                                               for x in OFFSETS}
            for w in WIDTHS:
                stats["crop_and_mask_min_by_word"][str(w)]={
                    k:min(sample[k]["ink_height"] for sample in scan_results[str(w)].values())
                    for k in after_words}
                stats["crop_below_10_offsets_by_word"][str(w)]={
                    word:[int(x) for x,sample in scan_results[str(w)].items() if sample[word]["ink_height"]<10]
                    for word in after_words}
            minimum_actual=min(v["ink_height"] for size in stats["mcp_after"].values()
                               for offset in size.values() for v in offset.values())
            minimum_modeled=min(v for size in stats["crop_and_mask_min_by_word"].values() for v in size.values())
            accepted=minimum_actual>=10 and minimum_modeled>=10

            # Restore the same no-role pixels to prove the background/texture
            # underneath the approved edit was untouched, then deliver once.
            await change(opacity=0)
            equal_pixels(picture(await full()),bg)
            await change(opacity=1)
            text_evidence = {}
            for text, expected_lines in ((TAGLINE,2),(NAME,1)):
                [layer] = [id_ for id_ in tracked if state_after[id_].get("props",{}).get("text")==text]
                props = state_after[layer]["props"]
                await call("update_shapes",{"updates":[{"id":layer,"opacity":0}]})
                no_text = await mobile()
                await call("update_shapes",{"updates":[{"id":layer,"opacity":1}]})
                observations = {}
                for x in OFFSETS:
                    crop_diffs = mask(picture(no_text[(x,320)]),picture(after[(x,320)])).point(
                        lambda i:255 if i>=THRESHOLD else 0)
                    observed = [y for y in range(crop_diffs.height) if crop_diffs.crop((0,y,crop_diffs.width,y+1)).getbbox()]
                    spans = []
                    for _, section in groupby(enumerate(observed),lambda pair:pair[1]-pair[0]):
                        band=[y for _,y in section]
                        start,end=band[0],band[-1]+1
                        bbox=crop_diffs.crop((0,start,crop_diffs.width,end)).getbbox()
                        spans.append({"ink_height":end-start, "ink_bbox":[bbox[0],start,bbox[2],end]})
                    assert len(spans)==expected_lines, (text,x,spans)
                    observations[str(x)] = spans
                text_evidence[text] = {"native_font_size":props["size"],"font_weight":props["weight"],"actual_320":observations}
            assert await mobile()==after
            assert await page.evaluate(GET_STATE,tracked)==state_after
            role_gap = {}
            for x in OFFSETS:
                role_ink = stats["mcp_after"]["320"][str(x)]
                tagline_lines=text_evidence[TAGLINE]["actual_320"][str(x)]
                name_line,=text_evidence[NAME]["actual_320"][str(x)]
                role_gap[str(x)] = {
                    "between_role_lines_px":min(role_ink[k]["box"][1] for k in ("AI","Creative","Tools"))-
                        max(role_ink[k]["box"][3] for k in ("Product","Lead")),
                    "role_to_tagline_px":tagline_lines[0]["ink_bbox"][1]-max(row["box"][3] for row in role_ink.values()),
                    "tagline_to_name_px":name_line["ink_bbox"][1]-tagline_lines[-1]["ink_bbox"][3],
                }
            report=await call("export_artboard",{"id":frame,"width":CANVAS[0],"height":CANVAS[1]})
            assert report["status"]=="done" and report["id"]==frame
            outcome_url=urljoin(app_url,report["url"])
            actual=(await page.request.get(outcome_url))
            png=await actual.body()
            assert actual.ok and sha256(png).hexdigest()==report["sha256"]==GOLD_SHA
            assert png == Path(os.environ["LINKEDIN_GOLD"]).read_bytes()
            equal_pixels(picture(png),new)
            delivery=await page.evaluate(DELIVERY,frame)
            for _ in range(80):
                saved = (await (await page.request.get(backend)).json())["document"]["store"]
                if saved[frame]["meta"].get("exported")==delivery and saved[role]["props"]["text"]==ROLE_TEXT:
                    break
                await page.wait_for_timeout(125)
            else:
                raise AssertionError("Role-only update and delivery metadata did not save")
            await context.close()
            ws_forward.clear()
            monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
            mcp_commands._pages.clear()
            context = await fresh_context()
            page=await open_editor()
            assert await page.evaluate(GET_STATE,tracked)==state_after
            assert await page.evaluate(DELIVERY,frame)==delivery
            assert await (await page.request.get(asset_url)).body()==original
            assert await mobile()==after
            assert await full()==after_full
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            await page.evaluate("id => { window.__caEditor.select(id); }",frame)
            await page.get_by_title("Export Artboard",exact=True).click()
            modal = page.locator(".ca-modal__card").filter(has_text="Export Options")
            await modal.get_by_role("button",name="PNG",exact=True).click()
            await modal.get_by_role("button",name="1x",exact=True).click()
            await modal.get_by_role("checkbox").uncheck()
            await page.screenshot(path=OUT/"cold-1x-toolbar.jpg",quality=91,animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")],mask_color="#ffffff")
            async with page.expect_download() as downloaded:
                await modal.get_by_role("button",name="Export",exact=True).click()
            cold = Path(await (await downloaded.value).path()).read_bytes()
            cold_sha = sha256(cold).hexdigest()
            cold_delta = mask(picture(png),picture(cold)).getbbox()
            assert cold_sha == GOLD_SHA and cold==png
            for x in OFFSETS:
                (OUT/f"actual-320-x{x}.png").write_bytes(after[(x,320)])
            _role_y = [k for k in role_gap.values()]
            assert all(k["role_to_tagline_px"]>0 for k in _role_y)
            receipt={
                "scope":"single local editable role design candidate, not a platform or user-direction decision",
                "pins":PLAN["pins"],"prior_artboard_sha256":CONFIG["artboard_sha256"],
                "original_paid_board_sha256":CONFIG["paid_direction_board_sha256"],
                "paid_texture_crop_unchanged":True,"candidate_sha256":sha256(png).hexdigest(),
                "role_shape_id":role,"same_role_shape_id":True,"edited_role_fields":["text","size","y"],
                "exact_role_copy_whitespace_normalized":BEFORE_ROLE,"native_role_copy":ROLE_TEXT,
                "role_size_px":ROLE_SIZE,"role_local_y_px":ROLE_TOP,
                "frozen_availability_at_320_390": {str(w): {"role": historical["candidate_viewport_stress"]["resampled_display_ink"][str(w)]["252"][BEFORE_ROLE]["height_px"],
                  "name": historical["candidate_viewport_stress"]["resampled_display_ink"][str(w)]["252"]["Alex Chen"]["height_px"]} for w in WIDTHS},
                "ink_threshold_max_channel":THRESHOLD,"results":stats,
                "minimum_mcp_word_ink":minimum_actual,"minimum_full_envelope_word_ink":minimum_modeled,
                "widths":WIDTHS,"source_width":CROP_SIZE[0],"avatar_reservation_viewport_local":CONFIG["viewport_avatar_reservation"],
                "all_ink_visible_and_avatar_safe_windows":avatar_pass,"tested_windows":253,
                "role_actual_ink_box":new_ink.getbbox(),"changed_box":changed.getbbox(),"changed_pixels":diff_count,
                "role_to_tagline_source_gap_px":hist_glyphs[1]["ink_bbox"][1]-new_ink.getbbox()[3],
                "outside_role_allowed_box_pixels":0,"hidden_role_background_matches_RGBA":True,
                "right_direction_answer":None,"platform_verified":False,"final_status":"HOLD",
                "local_role_readability":"PASS" if accepted else "HOLD","same_reopened_preview_bytes":True,
                "supplier_calls":0,"supplier_cost_usd":0,"shared_tool_calls":dict(calls),
                "fresh_browser_context":True,"cold_toolbar_sha256":cold_sha,"cold_toolbar_pixel_difference_box":cold_delta,
                "no_lovart_bytes_loaded_or_uploaded":True,"other_editable_text_320":text_evidence,"actual_320_gaps":role_gap,
                "cta_layer_present":False,"native_text_layers":3,
            }
            (OUT/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
            compare_sheet(before,after,stats,accepted)
            assert accepted, (minimum_actual,minimum_modeled)
        finally:
            await browser.close()
