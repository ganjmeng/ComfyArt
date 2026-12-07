"""One tools-free refinement on a crop guided by the first official prediction."""
import asyncio
import base64
from contextlib import asynccontextmanager
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import subprocess
from urllib.request import getproxies
from urllib.parse import urlencode, urljoin, urlsplit

import aiohttp
from PIL import Image, ImageChops
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_complete, mcp_commands, provider_admin
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ["CRT_VISION_OUT"])
MODE = os.environ["CRT_VISION_MODE"]
SPEC = json.loads((ROOT.parent / "GRID.json").read_text())
MODEL = "deepseek-flash"
OFFICIAL_HOST = "api.deepseek.com"
IOU_MIN = .80
PRIOR = ROOT.parent / "coarse"
PRIOR_RESPONSE_SHA = "bfa2802fe971b103378c9edea62b5c2a07cf347e841951c9827c7625fac29e81"
PRIOR_PREVIEW_SHA = "c983c26849d085e3a904a076790d9e53b7bc3d5c2332e3d0ba11eef0c5a30019"
FULL_IMAGE_PADDING = (.045, .075, .045, .060)
PROMPT = (
    'Find just the field of rectangular step-sequencer cells in this cropped image. The top and '
    'bottom edges must be the lines the first and last rows of cells directly touch. Use the '
    'first and last vertical rails that bound those cells for the side edges. Leave out the '
    'number strip above, the gap below the final cell row, the bright enclosing panel outline, '
    'and the playback and signal controls underneath. Return exactly {"bbox":[left,top,right,bottom]} '
    'using fractions of this supplied crop from 0 to 1. No explanation or other fields.'
)


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def save(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def image_receipt(raw, fmt):
    with Image.open(BytesIO(raw)) as image:
        require(image.format == fmt, f"Expected a {fmt} preview.")
        image.load()
        colors = image.convert("RGB")
        channels = ImageChops.difference(colors.getchannel("G"), colors.getchannel("R"))
        require(channels.getextrema()[1] > 120 and colors.getchannel("G").getextrema()[0] < 32,
                "Preview lacks the archived dark green CRT artwork.")
        return {"sha256": sha(raw), "bytes": len(raw), "pixels": list(image.size), "format": fmt}


def plausible_box(box):
    return (type(box) is list and len(box) == 4
            and all(type(edge) in (int, float) and math.isfinite(edge) and 0 <= edge <= 1 for edge in box)
            and box[0] < box[2] and box[1] < box[3])


def crop_native(preview):
    raw_response = (PRIOR / "response.json").read_bytes()
    raw_preview_receipt = (PRIOR / "preview.json").read_bytes()
    require(sha(raw_response) == PRIOR_RESPONSE_SHA and sha(raw_preview_receipt) == PRIOR_PREVIEW_SHA,
            "The first official localization evidence did not match its fixed fingerprints.")
    coarse = json.loads(raw_response)
    prior_preview = json.loads(raw_preview_receipt)
    require(coarse.get("http") == 200 and coarse.get("model") == MODEL and coarse.get("json_valid")
            and plausible_box(coarse.get("bbox")), "No valid first-stage provider bbox can be refined.")
    full = image_receipt(preview, "PNG")
    require(full == prior_preview["png"], "Current native preview differs from the first official preview.")
    width, height = full["pixels"]
    x0, y0, x1, y1 = coarse["bbox"]
    pad_left, pad_top, pad_right, pad_bottom = FULL_IMAGE_PADDING
    crop = (
        max(0, math.floor(width * (x0 - pad_left))),
        max(0, math.floor(height * (y0 - pad_top))),
        min(width, math.ceil(width * (x1 + pad_right))),
        min(height, math.ceil(height * (y1 + pad_bottom))),
    )
    buf = BytesIO()
    with Image.open(BytesIO(preview)) as img:
        img.crop(crop).save(buf, format="PNG")
    cropped = buf.getvalue()
    return cropped, {
        "full_png": full, "cropped_png": image_receipt(cropped, "PNG"),
        "prior_response_sha256": PRIOR_RESPONSE_SHA, "prior_preview_receipt_sha256": PRIOR_PREVIEW_SHA,
        "coarse_bbox": coarse["bbox"], "coarse_iou": coarse["iou"],
        "crop_px": list(crop), "padding_basis": "fraction_of_full_native_preview",
        "padding": FULL_IMAGE_PADDING,
    }


def map_coordinates(box, crop_info, *, to_full):
    x, y, right, bottom = crop_info["crop_px"]
    width, height = crop_info["full_png"]["pixels"]
    origin = (x, y)
    span = (right - x, bottom - y)
    extent = (width, height)
    return [
        (origin[axis] + edge * span[axis]) / extent[axis] if to_full
        else (edge * extent[axis] - origin[axis]) / span[axis]
        for axis, edge in zip((0, 1, 0, 1), box, strict=True)
    ]


def score(text, crop_info):
    response = {"response_sha256": sha(text.encode()), "json_valid": False}
    try:
        value = json.loads(text)
    except ValueError:
        return response
    if type(value) is not dict or set(value) != {"bbox"} or not plausible_box(value["bbox"]):
        return response
    actual = map_coordinates(value["bbox"], crop_info, to_full=True)
    expected = [edge / SPEC["canvas"][i % 2] for i, edge in enumerate(SPEC["grid"])]

    def area(box):
        return (box[2] - box[0]) * (box[3] - box[1])

    overlap = (max(0, min(actual[2], expected[2]) - max(actual[0], expected[0]))
               * max(0, min(actual[3], expected[3]) - max(actual[1], expected[1])))
    iou = overlap / (area(actual) + area(expected) - overlap)
    return {
        **response, "json_valid": True, "crop_bbox": value["bbox"], "bbox": actual,
        "reference_bbox": expected, "iou": iou, "coarse_iou": crop_info["coarse_iou"],
        "iou_delta": iou - crop_info["coarse_iou"],
        "absolute_edge_errors": [abs(measured - target) for measured, target in zip(actual, expected, strict=True)],
        "iou_minimum": IOU_MIN, "pass": iou >= IOU_MIN,
    }


@pytest.fixture
async def native_host(monkeypatch):
    from server import PromptServer

    async for url in app_url.__wrapped__(None, monkeypatch):
        monkeypatch.setattr(PromptServer.instance, "port", urlsplit(url).port)
        yield url


@asynccontextmanager
async def native_preview(host, ws_forward, source):
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
            await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
            page = await ctx.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')")
            await page.goto(host + "?project=crt-vision-smoke&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            project, _ = await _bind_open_project(page)
            await page.locator("input[type=file][accept*=image]").first.set_input_files(source)
            await page.locator(".tl-image").first.wait_for()

            [shape] = [item for item in (await mcp_commands.submit_command("get_canvas", {}, project))["shapes"]
                       if item["type"] == "image"]
            require(shape["pixels"] == "2048x1536", "The virtual canvas did not use the archived base.")
            asset_path = urlsplit(shape["url"])
            require(not asset_path.scheme and not asset_path.netloc and asset_path.path == "/api/view",
                    "The displayed artwork was not a local native asset.")
            imported = await page.request.get(urljoin(host, shape["url"]), max_redirects=0)
            require(imported.ok and sha(await imported.body()) == SPEC["source_sha256"],
                    "Displayed canvas artwork hash did not match the fitted source.")
            view = await mcp_commands.submit_command("view_canvas", {"ids": [shape["id"]], "max_px": 1568}, project)
            preview = base64.b64decode(view["png"], validate=True)
            info = image_receipt(preview, "PNG")
            width, height = info["pixels"]
            require(width / height == 4 / 3, "The native single-shape preview was padded or cropped.")
            require(view["bounds"]["width"] / view["bounds"]["height"] == 4 / 3,
                    "The preview's reported shape bounds do not match the source aspect ratio.")

            for _ in range(60):
                saved = await page.request.get(urljoin(host, f"/api/comfyart/projects/{project}"))
                if saved.ok and shape["id"] in (await saved.text()):
                    break
                await asyncio.sleep(.1)
            else:
                raise AssertionError("The target project was not saved while the browser tab was open.")

            cropped, crop_info = crop_native(preview)
            (OUT / "focus-preview.png").write_bytes(cropped)
            file = await page.request.post(urljoin(host, "/api/upload/image"), multipart={
                "image": {"name": "crt-vision-refinement.png", "mimeType": "image/png", "buffer": cropped},
                "subfolder": "vision-smoke", "type": "input",
            }, max_redirects=0)
            require(file.ok, "Native preview could not be kept as a local view reference.")
            ref = await file.json()
            path = "/api/view?" + urlencode({"filename": ref["name"], "subfolder": ref["subfolder"], "type": ref["type"]})
            # The route and native browser remain connected until the one-shot completes.
            yield page, project, path, {"png": info, "bounds": view["bounds"], "shape_id": shape["id"], "crop": crop_info}
        finally:
            await browser.close()


def inspect_post(body, crop_info):
    require(isinstance(body, dict), "Unexpected upstream body container.")
    require(body.get("model") == MODEL and not body.get("tools") and not body.get("tool_choice"),
            "This check only supports one tools-free Flash request.")
    [message] = body.get("messages", [])
    require(message.get("role") == "user", "Vision input must be one user message.")
    text, image = message.get("content", [])
    require(text.get("type") == "text" and text.get("text") == PROMPT,
            "The official request does not carry the frozen blind prompt.")
    local_url = (image.get("image_url") or {}).get("url", "")
    require(image.get("type") == "image_url" and local_url.startswith("data:image/jpeg;base64,"),
            "The official request did not include an inline JPEG preview.")
    result = image_receipt(base64.b64decode(local_url.partition(",")[2], validate=True), "JPEG")
    require(max(result["pixels"]) <= 1568 and result["pixels"] == crop_info["cropped_png"]["pixels"],
            "The official JPEG changed the selected crop dimensions.")
    return result


@pytest.mark.asyncio
async def test_vision_smoke(native_host, ws_forward, monkeypatch):
    require(MODE in {"dry", "live"}, "Specify an explicit fixture mode.")
    if MODE == "live":
        require(os.environ.get("CRT_VISION_REFINE_LIVE") == "yes", "Explicit live authorization is required.")
    pin = json.loads((ROOT / "PIN.json").read_text())
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD:dist"], text=True).splitlines()
    require(actual == [pin["head"], pin["dist"]], "Product commit and dist must match the exact fixture pin.")
    source = Path(os.environ["CRT_VISION_SOURCE"])
    require(sha(source.read_bytes()) == SPEC["source_sha256"], "Fitted source hash mismatch.")

    # The one-shot route is independent of the chat UI. Disabling chat also
    # prevents the browser from starting the official model-catalog probe.
    write_settings(**{"bot-provider": "local-llm", "enable-bot": False, "enable-mcp": True,
                      "llm_mode": "official", "llm_provider": "deepseek"})
    route = provider_admin.llm_route()
    require(route and route.get("model") == MODEL and route.get("adapter") == "deepseek_official",
            "The production official Flash profile is not active.")
    if MODE == "dry":
        monkeypatch.setattr(provider_admin, "_env_configured", lambda name: name == "DEEPSEEK_API_KEY")

    permitted, posts, blocked = False, 0, 0
    jpeg_receipt, usage, upstream = {}, {}, {}
    crop_info = {}
    remote_transport = bot_complete._completion_transport
    request = aiohttp.ClientSession._request
    marker = ROOT / "live-attempt.json"

    async def restrict_http(session, method, url, *args, **kwargs):
        nonlocal posts, blocked
        target = urlsplit(str(url))
        if target.hostname in {"127.0.0.1", "localhost", "::1"}:
            return await request(session, method, url, *args, **kwargs)
        authorized = (
            MODE == "live" and permitted and marker.is_file() and posts == 0
            and target.scheme == "https" and target.hostname == OFFICIAL_HOST and target.port in (None, 443)
            and target.path == "/chat/completions" and method.upper() == "POST" and not target.query
        )
        if not authorized:
            blocked += 1
            raise AssertionError("Blocked a non-loopback request outside the single official vision call.")
        proxy = getproxies().get("https")
        require(bool(proxy), "Cloud HTTPS proxy must be present before the external request.")
        posts += 1
        kwargs.update(allow_redirects=False, proxy=proxy)
        try:
            reply = await request(session, method, url, *args, **kwargs)
            upstream["http_status"] = reply.status
            return reply
        except (TimeoutError, aiohttp.ClientError, OSError) as exc:
            upstream["transport_exception"] = type(exc).__name__
            raise

    async def one_transport(session, method, url, *, headers, json_body=None, timeout=120):
        nonlocal permitted
        require(not jpeg_receipt and method.upper() == "POST" and url == "https://api.deepseek.com/chat/completions",
                "More than one vision transport or wrong official endpoint.")
        jpeg_receipt.update(inspect_post(json_body, crop_info))
        if MODE == "dry":
            expected = [x / SPEC["canvas"][i % 2] for i, x in enumerate(SPEC["grid"])]
            coords = map_coordinates(expected, crop_info, to_full=False)
            require(plausible_box(coords), "Dry reference ROI falls outside its first-prediction crop.")
            return {"id": "loopback-vision-refinement-stub",
                    "choices": [{"message": {"content": json.dumps({"bbox": coords})}}],
                    "usage": {"prompt_tokens": 30, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 30,
                              "completion_tokens": 20, "total_tokens": 50}}
        with marker.open("x") as handle:
            json.dump({"pin": pin, "model": MODEL, "preview": jpeg_receipt, "prompt_sha256": sha(PROMPT.encode()),
                       "prior_response_sha256": PRIOR_RESPONSE_SHA, "crop_px": crop_info["crop_px"]},
                      handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        permitted = True
        try:
            data = await remote_transport(session, method, url, headers=headers, json_body=json_body, timeout=timeout)
            reported = data.get("usage") or {}
            for field in ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens", "total_tokens"):
                if type(reported.get(field)) is int:
                    usage[field] = reported[field]
            return data
        finally:
            permitted = False

    monkeypatch.setattr(aiohttp.ClientSession, "_request", restrict_http)
    monkeypatch.setattr(bot_complete, "_completion_transport", one_transport)
    (OUT / "prompt.txt").write_text(PROMPT + "\n")
    try:
        async with native_preview(native_host, ws_forward, source) as (page, project, preview, receipt):
            crop_info = receipt["crop"]
            save("preview.json", {"pin": pin, "source_sha256": SPEC["source_sha256"], **receipt})
            res = await page.request.post(urljoin(native_host, "/api/comfyart/llm/complete"),
                                          data={"text": PROMPT, "images": [preview], "project": project}, max_redirects=0)
            if not res.ok:
                save("response.json", {"http": res.status, "model": MODEL, "error_recorded": True})
                raise AssertionError(f"One-shot official route returned HTTP {res.status}.")
            reply = await res.json()
            require(reply.get("model") == MODEL and isinstance(reply.get("text"), str), "Unexpected route response.")
            quality = score(reply["text"], crop_info)
            save("response.json", {"http": res.status, "model": MODEL, "usage": usage, **quality})
            require(quality.get("pass") is True, "Vision output did not pass the frozen geometric score.")
            if MODE == "dry":
                require(max(quality["absolute_edge_errors"]) < 1e-9, "Crop-to-full coordinate round trip drifted.")
    finally:
        save("transport.json", {"mode": MODE, "model": MODEL, "vision_posts": posts, "wave_speed_requests": 0,
                                "blocked_non_loopback_attempts": blocked, "available_tools": 0, "official_transport": upstream, "jpeg": jpeg_receipt,
                                "prompt_sha256": sha(PROMPT.encode()), "crop_px": crop_info.get("crop_px"),
                                "prior_response_sha256": PRIOR_RESPONSE_SHA})
    require(blocked == 0 and posts == (MODE == "live"), "Expected one live HTTP POST or zero dry, with no other attempts.")
