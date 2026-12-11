"""Read-only external Skill run through the normal Composer and real vision planner."""
from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
import ssl
from subprocess import check_output
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile, ZipInfo

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from visual_answer import inspect_answer
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
from ComfyArt.api.bot_media import planner_jpeg
from ComfyArt.bot.llm_call_guard import LLM_CALL_CONFIG, conversation_max_tokens
from test_native_safe_banner import CONFIG, CANVAS, CROP, DELIVERY, LIMITS, STATE, original

OUT = Path(os.environ["YTBANNER_OUT"])
CONTROL = Path(os.environ["YTBANNER_CONTROL"])
OFFLINE = os.getenv("YTBANNER_OFFLINE") == "1"
CHAT_CAP_SET = "COMFYART_LLM_MAX_TOKENS_CHAT" in os.environ
EXPECTED_CAP = conversation_max_tokens()
EXPECTED_PINS = os.getenv("YTBANNER_EXPECTED_PINS", " ".join(CONFIG["pins"])).split()
EXPECT_SCHEMA_PROJECTION = os.getenv("YTBANNER_EXPECT_SCHEMA_PROJECTION") == "1"
MODEL = "openai/gpt-4.1-mini"
BASE = "https://llm.wavespeed.ai/v1"
PUBLIC_CROP_SHA = {
    320: "b3bedb26b551d7389bcae2a519cf711bdbacbe8bc093841853051e0bfa9c16e4",
    390: "5ceecf9c0f94571d151d9109182e1d7a27a735006572ef8e3ed3a9706f15ee5e",
}
SLUG = "mobile-artboard-inspection"
TITLE = "Mobile Artboard Inspection"
SKILL = """---
name: Mobile Artboard Inspection
description: Inspect the same artboard crop at two mobile widths before providing grounded visual feedback.
---

Read this skill first. Use the exact editable frame ID and both view_canvas
arguments supplied in the user brief. If the frame ID is already provided you
can use it directly. Otherwise call get_canvas once to find the frame.
Request both view_canvas calls in one assistant tool-call batch, with 320 first.
Wait for both image results. Answer the visual question separately for each
preview using only their visible artwork. If either view cannot be seen, say
so. This is an inspection only. Do not edit the canvas, export or generate media.
"""
QUESTION = ("On each preview, from which side does the most prominent painted stroke approach the text, "
            "and what is its dominant color? What warm color accents can you see on that stroke? "
            "Give one short line per width. Judge the artwork itself, not the editable text.")


def digest(data):
    return sha256(data).hexdigest()


def decode_image(data):
    with Image.open(BytesIO(data)) as im:
        result = {"format": im.format, "size": list(im.size), "bytes": len(data), "sha256": digest(data)}
        im.verify()
    return result


def media_receipts(messages, allowed):
    found = []
    for message in messages:
        for item in message.get("content", []) if isinstance(message.get("content"), list) else []:
            if item.get("type") != "image_url":
                continue
            url = item["image_url"]["url"]
            header, payload = url.split(",", 1)
            assert header == "data:image/jpeg;base64"
            evidence = decode_image(b64decode(payload, validate=True))
            # Outbound image allowlisting uses only the two already-reviewed benchmark crops.
            assert evidence["sha256"] in allowed
            found.append({"role": message["role"], **evidence})
    assert len(found) <= 2
    return found


def view_result_groups(messages):
    """Assert contiguous role=tool answers before synthetic view image messages."""
    checked = []
    for index, assistant in enumerate(messages):
        tools = assistant.get("tool_calls") or []
        if assistant.get("role") != "assistant" or not any(
                call["function"]["name"] == "view_canvas" for call in tools):
            continue
        result_start = index + 1
        follow = result_start + len(tools)
        results = messages[result_start:follow]
        expected = [call["id"] for call in tools]
        assert [item["role"] for item in results] == ["tool"] * len(expected)
        assert [item.get("tool_call_id") for item in results] == expected
        images = []
        while follow + len(images) < len(messages):
            item = messages[follow + len(images)]
            content = item.get("content")
            if item.get("role") != "user" or not isinstance(content, list):
                break
            parts = [part for part in content if part.get("type") == "image_url"]
            if not parts:
                break
            assert len(parts) == 1
            assert parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            images.append(item["role"])
        view_count = sum(call["function"]["name"] == "view_canvas" for call in tools)
        assert len(images) <= view_count
        checked.append({"assistant_tool_names": [call["function"]["name"] for call in tools],
                        "assistant_tool_ids": expected,
                        "contiguous_tool_result_ids": [item["tool_call_id"] for item in results],
                        "following_jpeg_message_roles": images, "view_call_count": view_count,
                        "ordered_roles": ["assistant", *(item["role"] for item in results), *images]})
    return checked


def validate_synthetic_text(messages):
    text = json.dumps([
        {**message, "content": [part for part in message["content"] if part.get("type") != "image_url"]}
        if isinstance(message.get("content"), list) else message for message in messages
    ], ensure_ascii=False)
    for reserved in ("/workspace/", "/home/", "/tmp/comfyart", "http://127.0.0.1", "http://localhost",
                     "isolated-binding", "data:image", "step-2-original.png"):
        if reserved in text:
            raise ValueError("Unexpected local metadata in outbound prompt")
    if re.search(r"\b(?:wsk_live_|sk-)[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9_-]{20,}", text):
        raise ValueError("Unexpected credential pattern in outbound prompt")
    return len(text.encode("utf-8"))


@pytest.fixture
async def vision_transport(monkeypatch, local_app, mock_ws):
    from ComfyArt.api import wavespeed

    calls, provider, blocked, supply = [], [], [], []
    exact = {limit: (CONTROL/f"mcp-crop-{limit}.png").read_bytes() for limit in (320, 390)}
    jpeg = {limit: b64decode(planner_jpeg(data)["data"], validate=True) for limit, data in exact.items()}
    reference = {limit: {"mcp": decode_image(exact[limit]), "planner": decode_image(jpeg[limit])}
                 for limit in (320, 390)}
    for limit in (320, 390):
        assert tuple(reference[limit]["mcp"]["size"]) == LIMITS[limit]
        assert reference[limit]["mcp"]["sha256"] == PUBLIC_CROP_SHA[limit]
    allowed = {value["planner"]["sha256"] for value in reference.values()}
    binding = None
    if not OFFLINE:
        bindings = Path(os.environ["YTBANNER_BINDINGS"])
        binding = next(shlex.split(row.partition("=")[2])[0] for row in bindings.read_text().splitlines()
                       if row.removeprefix("export ").startswith("WAVESPEED_API_KEY="))
    cert = os.getenv("SSL_CERT_FILE") or os.getenv("CODEX_PROXY_CERT")
    tls = ssl.create_default_context(cafile=cert)
    original_request = aiohttp.ClientSession._request
    count = 0
    offline_server = None
    if OFFLINE:
        async def models(request):
            return web.json_response({"data": [{"id": MODEL, "max_context_tokens": 1047576}]})

        async def scripted(request):
            body = await request.json()
            prompt = json.dumps(body["messages"], ensure_ascii=False)
            frame = re.search(r"Frame id: (shape:[\w-]+)", prompt).group(1)
            replies = [
                [("skill", {"action": "read", "id": SLUG})],
                [("get_canvas", {})],
                [("view_canvas", {"ids": [frame], "crop": CROP, "max_px": limit}) for limit in (320, 390)],
            ]
            choice = {"role": "assistant", "content": None}
            reason = "tool_calls"
            if count <= len(replies):
                choice["tool_calls"] = [
                    {"id": f"call_{count}_{slot}", "type": "function", "function": {
                        "name": name, "arguments": json.dumps(arguments)}}
                    for slot, (name, arguments) in enumerate(replies[count - 1])
                ]
            else:
                reason = "stop"
                choice["content"] = "320: Blue from right with yellow and orange.\n390: Blue from right with yellow and orange."
            return web.json_response({"id": f"loopback-{count}", "model": MODEL,
                                      "choices": [{"message": choice, "finish_reason": reason}]})

        offline_app = web.Application()
        offline_app.router.add_get("/v1/models", models)
        offline_app.router.add_post("/v1/chat/completions", scripted)
        offline_server = TestServer(offline_app)
        await offline_server.start_server()
    shared.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "custom", "llm_provider": "wavespeed", "bot-local-llm-url": BASE,
        "bot-model-local-llm": MODEL, "bot-local-llm-key": "isolated-binding", "memory-enabled": False,
        "proactive-memory": False, "proactive-review": False, "proactive-skills": False,
        "agent-credits-usd": 2.0,
    })

    async def reject_upload(*args, **kwargs):
        supply.append("upload")
        raise AssertionError("Generation supplier upload prohibited in inspection")

    async def restricted(session, method, url, *args, **kwargs):
        nonlocal count
        address = urlsplit(str(url))
        method = method.upper()
        payload = kwargs.get("json")
        if address.hostname in {"127.0.0.1", "localhost", "::1"}:
            if method == "POST" and address.path.startswith("/api/v3"):
                supply.append(address.path)
                raise AssertionError("Media supplier routes prohibited in inspection")
            response = await original_request(session, method, url, *args, **kwargs)
            if address.path.endswith("/comfyart/mcp") and isinstance(payload, dict) and payload.get("method") == "tools/call":
                requested = payload["params"]
                value = await response.json()
                result = value.get("result", {})
                content = result.get("content", [])
                name = requested.get("name")
                tools = []
                for item in content:
                    if item.get("type") == "image":
                        tools.append(decode_image(b64decode(item["data"], validate=True)))
                entry = {"name": name, "args": requested.get("arguments"),
                         "ok": not result.get("isError") and "error" not in value,
                         "images": tools}
                if name in {"skill", "view_canvas"}:
                    raw = next((item.get("text", "") for item in content if item.get("type") == "text"), "")
                    if name == "skill":
                        entry["skill_document_matches"] = "same artboard crop at two mobile widths" in raw
                    else:
                        entry["view_metadata"] = None
                        if entry["ok"] and tools:
                            try:
                                entry["view_metadata"] = json.loads(raw)
                            except (TypeError, ValueError):
                                entry["view_error_kind"] = "invalid_metadata"
                        if not entry["ok"] or not tools:
                            entry["view_error_kind"] = "rpc_error" if "error" in value else "tool_error"
                            error = value.get("error")
                            message = str(error.get("message") or raw) if isinstance(error, dict) else raw
                            try:
                                validate_synthetic_text([{"role": "tool", "content": message}])
                            except ValueError:
                                entry["view_error"] = "Details outside the fixture scope."
                            else:
                                entry["view_error"] = message[:360]
                calls.append(entry)
                shared.save("native-tool-timeline.json", calls)
            return response
        if (address.scheme, address.netloc, address.query) != ("https", "llm.wavespeed.ai", "") or (
            method, address.path) not in {("POST", "/v1/chat/completions"), ("GET", "/v1/models")}:
            blocked.append({"method": method, "host": address.hostname, "path": address.path})
            raise AssertionError("Unexpected non-loopback request")
        event = {"method": method, "path": address.path, "transport": "loopback-scripted" if OFFLINE else "live"}
        if method == "POST":
            count += 1
            assert count <= 7
            body = payload or json.loads(kwargs.get("data", "{}"))
            assert body.get("model") == MODEL
            assert not body.get("stream", False)
            assert all(tool.get("type") == "function" for tool in body.get("tools", []))
            assert len(json.dumps(body, ensure_ascii=False).encode()) <= 400_000
            event["images"] = media_receipts(body["messages"], allowed)
            event["view_result_groups"] = view_result_groups(body["messages"])
            successful_view_images = sum(len(call["images"]) for call in calls
                                         if call["name"] == "view_canvas" and call["ok"])
            grouped_images = sum(len(group["following_jpeg_message_roles"]) for group in event["view_result_groups"])
            assert grouped_images == successful_view_images == len(event["images"])
            event["checked_synthetic_text_bytes"] = validate_synthetic_text(body["messages"])
            event["request_parameters"] = sorted(body)
            event["function_tool_count"] = len(body.get("tools", []))
            event["max_tokens"] = body.get("max_tokens")
            assert event["max_tokens"] == EXPECTED_CAP
            assert event["function_tool_count"] == 56
            ask_user, = [spec["function"]["parameters"] for spec in body["tools"]
                         if spec["function"]["name"] == "ask_user"]
            event["ask_user_root_keywords"] = sorted(ask_user)
            if EXPECT_SCHEMA_PROJECTION:
                assert ask_user.get("type") == "object"
                assert not ({"anyOf", "oneOf", "allOf", "enum", "const", "not"} & ask_user.keys())
            event["has_crop_schema"] = any(
                spec["function"]["name"] == "view_canvas" and
                "crop" in spec["function"]["parameters"]["properties"] for spec in body.get("tools", []))
        provider.append(event)
        headers = {key: val for key, val in kwargs.get("headers", {}).items() if key.lower() != "authorization"}
        kwargs["headers"] = headers
        kwargs["allow_redirects"] = False
        if offline_server is not None:
            url = offline_server.make_url(address.path)
        else:
            kwargs["headers"]["Authorization"] = f"Bearer {binding}"
            kwargs["ssl"] = tls
            if proxy := os.getenv("HTTPS_PROXY"):
                kwargs["proxy"] = proxy
        try:
            response = await original_request(session, method, url, *args, **kwargs)
            event["http"] = response.status
            if method == "POST":
                reply = await response.json(content_type=None)
                if response.status == 200:
                    choice = reply["choices"][0]
                    plan = choice["message"]
                    event.update({"usage": reply.get("usage"), "billing_cost": reply.get("cost"),
                                  "model": reply.get("model"), "id": reply.get("id"),
                                  "finish": choice.get("finish_reason"),
                                  "tools": [item["function"]["name"] for item in plan.get("tool_calls", [])]})
                else:
                    error = reply.get("error", {})
                    if isinstance(error, dict):
                        event["error_type"] = error.get("type")
                        event["error_code"] = error.get("code")
            return response
        except Exception as exc:
            event["exception"] = type(exc).__name__
            raise
        finally:
            shared.save("provider-http.json", provider)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", restricted)
    monkeypatch.setattr(wavespeed, "_upload", reject_upload)
    yield calls, provider, blocked, supply, reference
    if offline_server is not None:
        await offline_server.close()


async def choose_skill(page):
    file = ZipInfo(f"{SLUG}/SKILL.md")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(file, SKILL)
    package = buffer.getvalue()
    (OUT/"mobile-artboard-inspection.zip").write_bytes(package)
    await page.get_by_test_id("rail-skills").click()
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    await page.get_by_test_id("skill-import-zip-input").set_input_files(
        {"name": f"{SLUG}.zip", "mimeType": "application/zip", "buffer": package})
    await page.get_by_test_id("skill-import-dialog").wait_for(state="detached")
    await page.keyboard.press("Escape")
    owned = page.get_by_test_id("skills-group-yours")
    await owned.locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]').get_by_role(
        "heading", name=TITLE).click()
    await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(TITLE)
    return digest(package)


async def test_imported_skill_inspects_two_real_crops(local_app, mock_ws, ws_forward, vision_transport, monkeypatch):
    assert check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == EXPECTED_PINS
    base = original("911/lovart-ai/youtube-channel-banner/step-2-original.png", "left_blank_sha256", (2048, 1152))
    calls, provider, blocked, supply, control = vision_transport
    shared.save("crop-allowlist.json", control)

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/google-chrome")
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US",
                                                service_workers="block", accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
            await page.route("**/api/userdata?dir=*", _listing)
            await page.goto(local_app)
            package_sha = await choose_skill(page)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            project, _ = await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(
                {"name": "public-benchmark-backing.png", "mimeType": "image/png", "buffer": base})
            placed_source = await page.wait_for_function(r"""() => {
                const ed = window.__caEditor;
                return ed.getCurrentPageShapes().find(s => s.type === 'image'
                    && /\/view[?]/.test(ed.getAsset(s.props.assetId)?.props.src || ''))?.id;
            }""")
            source = await placed_source.json_value()
            endpoint = urljoin(local_app, f"/api/comfyart/mcp?project={project}")

            setup = Counter()
            async def native(name, arguments):
                setup[name] += 1
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": sum(setup.values()), "method": "tools/call",
                    "params": {"name": name, "arguments": arguments}}, timeout=35000)
                result = (await response.json())["result"]
                assert response.ok and not result.get("isError"), (name, result)
                return json.loads(result["content"][0]["text"])

            frame = (await native("create_frame", {"name": "Loomi Studio · editable review", "x": 1800, "y": 220,
                                                   "width": CANVAS[0], "height": CANVAS[1]}))["id"]
            backing = (await native("place_image", {"id": source, "frame": frame, "x": 0, "y": 0,
                        "width": CANVAS[0], "height": CANVAS[1],
                        "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}}))["id"]
            ids = []
            for line in CONFIG["lines"]:
                args = {key: val for key, val in line.items() if key != "band"}
                ids.append((await native("add_text", {**args, "frame": frame, "align": "left"}))["id"])
            await page.evaluate("() => document.fonts.ready")
            await page.evaluate("id => { window.__caEditor.select(id); window.__caEditor.zoomToSelection({ animation: { duration: 0 } }); window.__caEditor.selectNone(); }", frame)
            touched = [source, frame, backing, *ids]
            before = await page.evaluate(STATE, touched)
            assert await page.evaluate(DELIVERY, frame) is None
            # Establish the known exact preview before any provider POST. These direct calls do not enter Agent context.
            for limit in (320, 390):
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": 20 + limit, "method": "tools/call",
                    "params": {"name": "view_canvas", "arguments": {"ids": [frame], "crop": CROP, "max_px": limit}}},
                    timeout=35000)
                result = (await response.json())["result"]
                assert response.ok and not result.get("isError")
                image, = [item for item in result["content"] if item["type"] == "image"]
                assert digest(b64decode(image["data"], validate=True)) == control[limit]["mcp"]["sha256"]

            request_specs = [json.dumps({"ids": [frame], "crop": CROP, "max_px": limit},
                                        separators=(",", ":")) for limit in (320, 390)]
            brief = (
                f"Inspect the existing 2560×1440 editable frame using the selected Skill. Frame id: {frame}. "
                "Read the selected skill first. The frame ID is already supplied. After the skill read, "
                "request these two view_canvas calls together in one tool-call batch, in this order."
                f"\nview_canvas {request_specs[0]}\nview_canvas {request_specs[1]}\n"
                f"When both images are visible, {QUESTION}"
            )
            await page.locator(".ca-composer__input").fill(brief)
            async with page.expect_response(lambda response: response.request.method == "POST" and
                                            response.url.endswith("/send")) as sent:
                await page.locator('button.ca-composer__slot[data-slot=send]').click()
            response = await sent.value
            assert response.ok and response.request.post_data_json["skill_id"] == SLUG
            chat = urlsplit(response.url).path.split("/")[-2]
            shared.save("composer-skill-receipt.json", {"skill_id": SLUG, "package_sha256": package_sha,
                                                       "http": response.status, "user_question": QUESTION})

            def ended():
                messages = [msg for msg in shared.chat_store.list_messages(chat) if msg["role"] == "assistant"]
                return messages[-1] if messages and messages[-1]["status"] != "streaming" else None

            final = await shared._wait(ended, timeout=125)
            assert final
            blocks = [block for block in final.get("blocks", []) if block.get("type") in {"text", "error"}]
            answer = " ".join(b.get("text", "") for b in blocks)
            shared.save("agent-answer.json", {"status": final["status"], "answer": answer, "blocks": blocks})
            await page.screenshot(path=OUT/"native-imported-skill-inspection.png", full_page=False)
            assert await page.evaluate(STATE, touched) == before
            assert await page.evaluate(DELIVERY, frame) is None
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked or supply)
            assert final["status"] == "done", final["status"]
            reads = [call for call in calls if call["name"] == "skill"]
            assert len(reads) == 1 and reads[0]["ok"] and reads[0]["skill_document_matches"]
            assert reads[0]["args"].get("id") == SLUG and reads[0]["args"].get("action") == "read"
            crops = [call for call in calls if call["name"] == "view_canvas" and call["ok"] and call["images"]]
            assert [call["args"]["max_px"] for call in crops] == [320, 390]
            for call in crops:
                assert call["ok"] and call["args"]["ids"] == [frame] and call["args"]["crop"] == CROP
                assert call["images"] == [control[call["args"]["max_px"]]["mcp"]]
            context_reads = [call for call in calls if call["name"] == "get_canvas"]
            assert len(context_reads) <= 1 and all(call["ok"] for call in context_reads)
            assert {call["name"] for call in calls} <= {"skill", "get_canvas", "view_canvas"}
            final_call = [event for event in provider if event["method"] == "POST"][-1]
            assert final_call["http"] == 200 and final_call["has_crop_schema"]
            assert [image["sha256"] for image in final_call["images"]] == [
                control[320]["planner"]["sha256"], control[390]["planner"]["sha256"]]
            groups = final_call["view_result_groups"]
            assert sum(len(group["following_jpeg_message_roles"]) for group in groups) == 2
            grouped_two_view_calls = any(group["assistant_tool_names"] == ["view_canvas", "view_canvas"]
                                         for group in groups)
            if OFFLINE:
                assert grouped_two_view_calls
            answer_rows = inspect_answer(answer)
            shared.save("proof.json", {"status": "pass", "pins": EXPECTED_PINS, "model": MODEL,
                                      "transport": "loopback-scripted" if OFFLINE else "live",
                                      "source_sha256": digest(base), "crop": CROP,
                                      "read_only_scene_unchanged": True, "zero_media_supplier_operations": True,
                                      "checked_two_exact_agent_previews": True, "answer": answer,
                                      "answer_by_width": answer_rows,
                                      "application_chat_cap": EXPECTED_CAP,
                                      "cap_source": "process override" if CHAT_CAP_SET else "application default",
                                      "application_default_chat_cap": LLM_CALL_CONFIG["chat_max_tokens"],
                                      "function_tool_count": 56,
                                      "ask_schema_projection_checked": EXPECT_SCHEMA_PROJECTION,
                                      "view_result_groups": groups,
                                      "paired_views_in_same_assistant_batch": grouped_two_view_calls})
        finally:
            await browser.close()
