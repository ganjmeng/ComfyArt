"""Verify local user copy when the planner omits an uploaded product attachment."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import chat_store, paid_guard, providers
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from test_a_class_fullapp_e2e_911 import _attached, _bind_open_project, _calls, _reply, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_local_stage2_price import MODEL, NAMES, REFS, mock_ws


COPY = {
    "zh": "生成需要引用你已提供的商品图片。本次未提交、未扣费。",
    "en": "Generation needs the product image you already provided. Nothing was submitted or charged.",
}
BRIEF = {
    "zh": "用我上传的产品图片做一张极简商品图，保留瓶身的形状。",
    "en": "Use my uploaded product photo to create one minimalist product image and preserve the bottle shape.",
}
PRIVATE = ("loose:0", "generate_image", "put the shape id in refs")
VERBATIM = {"zh": "请把这个原因原文告诉用户", "en": "Tell the user this reason"}
USE_PUBLIC_ONLY = {"zh": "如需向用户说明，请只使用这段提示：", "en": "If you tell the user, use only this notice:"}


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_native_product_reference_guard_public_copy(app_url, mock_ws, local_agent, ws_forward, monkeypatch, lang):
    out = Path(os.environ["MANUAL_QUOTE_OUT"]) / lang
    out.mkdir()
    provider, state = local_agent
    store = SqliteRunStore()
    require_public_hint = os.environ.get("LOCAL_REQUIRE_PLANNER_PUBLIC_COPY") == "1"
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    original = paid_guard.before_call
    guard_calls = []
    private = []

    def observe(chat, name, args, *, external=False):
        result = original(chat, name, args, external=external)
        if name == "generate_image":
            guard_calls.append({"upload_required": paid_guard.TURNS[chat].refs == ["loose:0"],
                                "omitted_ref_args": not args.get("refs") and not args.get("base"),
                                "private_refusal": isinstance(result, str) and all(mark in result for mark in PRIVATE),
                                "external": external})
        return result

    monkeypatch.setattr(paid_guard, "before_call", observe)

    def respond(messages, index):
        if index == 0:
            assert [(row["id"], row["name"]) for row in _attached(messages)] == [("loose:0", NAMES[0])]
            return _calls(("generate_image", {
                "model": MODEL, "prompt": "Minimal blue bottle product studio image",
                "count": 1, "ratio": "1:1",
            }))
        private.extend(str(message.get("content") or "") for message in messages if message.get("role") == "tool")
        if any(USE_PUBLIC_ONLY[lang] in row and COPY[lang] in row for row in private):
            return _reply(COPY[lang])
        return _reply("本机参考图保护测试结束。" if lang == "zh" else "Local product reference guard replay finished.")

    state["respond"] = respond
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins[0] == os.environ["LOCAL_PINNED_HEAD"] and pins[2] == os.environ["LOCAL_PINNED_DIST"]
    native = {"app_uploads": 0, "app_generation_requests": 0}
    forwarded_refs = []

    def request_observer(request):
        if request.method != "POST":
            return
        path = urlsplit(request.url).path
        if path.endswith("/upload/image"):
            native["app_uploads"] += 1
        elif path.endswith("/wavespeed/run"):
            native["app_generation_requests"] += 1
        elif re.search(r"/bot/chats/[^/]+/send$", path):
            forwarded_refs.extend([[item["id"], item["name"]] for item in request.post_data_json.get("refs", [])])

    def receipt():
        return {"pins": pins, "lang": lang, "native": native, "guard_calls": guard_calls,
                "forwarded_refs": forwarded_refs, "reference_sha256": hashlib.sha256(REFS[0]).hexdigest(),
                "private_planner_received_required_id_tool_and_field": any(all(mark in row for mark in PRIVATE) for row in private),
                "private_planner_received_public_wording": any(USE_PUBLIC_ONLY[lang] in row and COPY[lang] in row for row in private),
                "private_planner_received_verbatim_directive": any(VERBATIM[lang] in row for row in private),
                "supplier_uploads": len(mock_ws["uploads"]), "supplier_generation_posts": len(mock_ws["submits"]),
                "supplier_polls": len(mock_ws["polls"]), "external_provider_requests": 0, "actual_spend_usd": "0"}

    def saved_messages():
        return chat_store.list_messages(state["chat"])

    def saved_blocks():
        return [block for message in saved_messages() for block in message.get("blocks", [])]

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900},
                                            locale="zh-CN" if lang == "zh" else "en-US", service_workers="block")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        page.on("request", request_observer)
        await page.add_init_script(
            f"localStorage.setItem('comfyart.lang','{lang}');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await _bind_open_project(page)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            assert await page.get_by_test_id("composer-skill-chip").count() == 0
            upload = page.locator('.ca-composer input[type="file"][multiple]').first
            await upload.set_input_files({"name": NAMES[0], "mimeType": "image/png", "buffer": REFS[0]})
            await expect(page.locator('[data-testid="composer-capsule"][data-loose]')).to_have_count(1)
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF[lang])
            await composer.press("Enter")
            assert await _wait(lambda: state["result"] is not None, timeout=20)
            assert forwarded_refs == [["loose:0", NAMES[0]]] and native["app_uploads"] == 1
            assert guard_calls == [{"upload_required": True, "omitted_ref_args": True, "private_refusal": True, "external": False}]
            assert receipt()["private_planner_received_required_id_tool_and_field"]
            assert not mock_ws["uploads"] and not mock_ws["submits"] and not mock_ws["polls"]
            assert native["app_generation_requests"] == 0
            await expect(page.locator(".ca-gen-card")).to_have_count(0)
            await expect(page.locator('.tl-shape[data-shape-type="image"] img')).to_have_count(0)
            body = await page.locator("body").inner_text()
            assert await _wait(lambda: any(block.get("type") == "tool_result" and block.get("name") == "generate_image" for block in saved_blocks()), timeout=5)
            blocks = saved_blocks()
            results = [block for block in blocks if block.get("type") == "tool_result" and block.get("name") == "generate_image"]
            notice = [block for block in blocks if block.get("type") == "notice"]
            public_reply = any(COPY[lang] in str(block.get("text") or "") for message in saved_messages()
                               if message.get("role") == "assistant" for block in message.get("blocks", [])
                               if block.get("type") == "text")
            native.update(public_copy_visible=COPY[lang] in body,
                          internal_markers_visible=[mark for mark in PRIVATE if mark in body],
                          stored_tool_error_clean=len(results) == 1 and results[0].get("text") == COPY[lang] and results[0].get("status") == "error",
                          stored_notice_clean=any(block.get("text") == COPY[lang] for block in notice),
                          reply_used_public_wording=public_reply)
            await page.screenshot(path=out / "product-reference-protection.png", animations="disabled")
            assert native["public_copy_visible"] and not native["internal_markers_visible"], "localized public copy missing or internal arguments exposed"
            assert native["stored_tool_error_clean"] and native["stored_notice_clean"]
            if require_public_hint:
                witness = receipt()
                assert witness["private_planner_received_public_wording"] and public_reply
                assert not witness["private_planner_received_verbatim_directive"]
            (out / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=out / "diagnostic.png", animations="disabled")
            (out / "diagnostic.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await browser.close()
