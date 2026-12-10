"""A protected review can inspect both exact PNGs before choosing an answer."""

import asyncio
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from PIL import Image
import pytest

from test_e2e_ask_card_960 import agent, no_paid_keys, ws_forward  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_e2e_lightbox_pan_911 import swipe
from test_skill_param_guard_e2e_956_957 import _call


@pytest.mark.parametrize("width", [390, 1280])
async def test_reviewed_artboard_inspection_preserves_selection_and_verified_bytes(
    app_url, agent, ws_forward, mock_ws, monkeypatch, width,
):
    import folder_paths
    from ComfyArt.api import chat_store, reviewed_artboard
    from ComfyArt.bot.providers import BotEvent

    size = (960, 1240)
    folder = Path(folder_paths.get_input_directory()) / "comfyart"
    folder.mkdir(parents=True, exist_ok=True)
    pins = {}
    options = []
    for key, title, color in (("a", "Amber", "peru"), ("b", "Paper", "ivory")):
        file = folder / f"review-{key}.png"
        Image.new("RGB", size, color).save(file)
        url = f"/api/view?filename={file.name}&subfolder=comfyart&type=input"
        pins[key] = {"id": f"shape:{key}", "url": url, "size": list(size),
                     "revision": key * 64, "sha256": sha256(file.read_bytes()).hexdigest()}
        options.append({"id": key, "label": title, "image_url": url})

    async def pin_fixture(chat_id, spec):
        chat = chat_store.get_chat(chat_id)
        spec[reviewed_artboard.PINS] = {
            "chat_id": chat_id, "owner": chat["user"], "project": chat["project"], "options": pins,
        }

    monkeypatch.setattr(reviewed_artboard, "pin_review", pin_fixture)

    async def review_script(actor, _turn, emit):
        actor.review_answer = await _call(actor, emit, "ask_user", {"allow_skip": False, "questions": [{
            "id": "direction", "prompt": "Which artboard should we deliver?",
            "options": options, "reviewed_artboards": True,
        }]}, 1)
        await emit(BotEvent(t="delta", text="Review recorded."))

    agent.steps = review_script
    mobile = width < 600
    allow_paper = asyncio.Event()
    reviewed_requests, answer_requests = [], []
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(
                viewport={"width": width, "height": 780}, is_mobile=mobile, has_touch=mobile,
            )
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
            await context.add_init_script("localStorage.setItem('comfyart.lang','en')")
            page = await context.new_page()
            await page.goto(app_url + f"?project=artboard-review-{width}&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.locator(".ca-composer").get_by_text(agent.label, exact=True).wait_for()

            async def review_response(route):
                option, = parse_qs(urlsplit(route.request.url).query)["option_id"]
                reviewed_requests.append(option)
                if option == "b":
                    await allow_paper.wait()
                await route.continue_()

            await page.route("**/review-image?*", review_response)
            page.on("request", lambda request: answer_requests.append(request.url)
                    if request.method == "POST" and urlsplit(request.url).path.endswith("/answer") else None)
            composer = page.locator(".ca-composer__input")
            await composer.fill("Review the precise design options.")
            await composer.press("Enter")
            card = page.get_by_test_id("question-dock").locator(".ca-q")
            amber = card.get_by_role("button", name="Inspect Amber", exact=True)
            await amber.focus()
            await amber.press("Enter")
            review = page.get_by_role("dialog", name="Review artboards")
            await pw.expect(review).to_be_visible()
            paper = review.get_by_role("button", name="B. Paper", exact=True)
            await pw.expect(paper).to_be_disabled()
            allow_paper.set()
            await pw.expect(paper).to_be_enabled()
            await review.get_by_role("button", name="1:1", exact=True).click()
            image = review.get_by_test_id("reviewed-artboard-image")
            await image.evaluate("img => img.decode()")
            assert await image.evaluate("img => [img.offsetWidth, img.offsetHeight]") == list(size)
            board = review.get_by_test_id("reviewed-artboard-viewport")
            axis = "scrollLeft" if mobile else "scrollTop"
            before = await board.evaluate("(e, axis) => e[axis]", axis)
            await board.evaluate("""(e, [axis, before]) => {
                const settled = () => {
                    if (e[axis] <= before) return
                    e.dataset.panSettled = 'true'
                    e.removeEventListener('scrollend', settled)
                }
                e.addEventListener('scrollend', settled)
            }""", [axis, before])
            if mobile:
                system = await context.new_cdp_session(page)
                view = await board.bounding_box()
                y = view["y"] + view["height"] / 2
                await swipe(system, (width - 48, y), (48, y))
            else:
                await board.focus()
                await board.press("ArrowDown")
            await pw.expect(board).to_have_attribute("data-pan-settled", "true")
            assert await board.evaluate("(e, axis) => e[axis]", axis) > before + (40 if mobile else 0)
            await board.evaluate("e => e.scrollTo({ left: 20, top: 90, behavior: 'instant' })")
            position = await board.evaluate("e => [e.scrollLeft, e.scrollTop]")
            await paper.click()
            await pw.expect(image).to_have_attribute("alt", "Paper")
            assert await board.evaluate("e => [e.scrollLeft, e.scrollTop]") == position
            blob_url = await image.get_attribute("src")
            png = await image.evaluate("async img => Array.from(new Uint8Array(await (await fetch(img.src)).arrayBuffer()))")
            assert sha256(bytes(png)).hexdigest() == pins["b"]["sha256"]
            await page.keyboard.press("Escape")
            await pw.expect(review).to_have_count(0)
            await pw.expect(amber).to_be_focused()
            await pw.expect(card.locator(".ca-q__submit")).to_be_disabled()
            assert sorted(reviewed_requests) == ["a", "b"] and not answer_requests

            await card.locator(".ca-q__opt").get_by_text("Paper", exact=True).click()
            await card.get_by_text("Option reasons (optional)", exact=True).click()
            reason = card.get_by_role("textbox", name="Paper", exact=True)
            await reason.fill("The type is more legible.")
            await amber.click()
            await review.get_by_role("button", name="Close", exact=True).click()
            await pw.expect(amber).to_be_focused()
            await pw.expect(reason).to_have_value("The type is more legible.")
            await pw.expect(card.locator(".ca-q__opt[data-on]")).to_contain_text("Paper")
            assert not answer_requests
            await card.locator(".ca-q__submit").click()
            await page.get_by_text("Review recorded.", exact=True).wait_for()
            assert len(answer_requests) == 1
            assert agent.review_answer["reviewed_artboard_frame_id"] == "shape:b"
            assert agent.review_answer["answers"]["direction"] == {
                "selected": ["b"], "option_reasons": {"b": "The type is more legible."},
            }
            assert not (await page.evaluate("url => fetch(url).then(() => true, () => false)", blob_url))
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            allow_paper.set()
            await browser.close()
