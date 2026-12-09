"""A shared image comparison keeps its user notes through chat reopen and a new turn."""

from hashlib import sha256
import os
from pathlib import Path
import re
from urllib.parse import urljoin

from PIL import Image

from test_e2e_ask_card_960 import agent, no_paid_keys, ws_forward  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_skill_param_guard_e2e_956_957 import _call


LABELS = ["On-air identity", "Quiet evening cover", "Late-night campaign"]
NOTES = {
    "a": "Too many competing details for a small avatar.",
    "b": "The wordmark is easiest to scan at cover size.",
    "c": "The high-contrast treatment is better suited to a launch.",
}
REAL_SHA256 = (
    "57e37bc50c315e5ea6f834988bd251457821765722c96810743daeccaef0984e",
    "bc78272a636079d388c14b2367b2704fb95e565681f494fa6c1842709b576366",
    "8d6664cb8425ac08738dec23a77692b4946d539697b608e686bf92798ab336a2",
)


async def test_skill_option_reasons_reopen_with_the_original_directions(app_url, mock_ws, agent, ws_forward):
    import folder_paths
    from ComfyArt.bot.providers import BotEvent

    proofs = os.environ.get("REVIEW_BOARD_DIR")
    captures = os.environ.get("REVIEW_SHOT_OUT")
    options = []
    expected_sha = []
    for i, (choice_id, label, color) in enumerate(zip("abc", LABELS, ("#998773", "#adcad0", "#8f7696")), 1):
        name = f"review-direction-{i}.png"
        local = folder_paths.STATE["base"] / "output" / name
        if proofs:
            local.write_bytes((Path(proofs) / f"board-{i:02}.png").read_bytes())
        else:
            Image.new("RGB", (480, 180), color).save(local)
        expected_sha.append(sha256(local.read_bytes()).hexdigest())
        options.append({"id": choice_id, "label": label, "image_url": "/api/view?type=output&filename=" + name})
    if proofs:
        assert tuple(expected_sha) == REAL_SHA256

    async def steps(a, turn, emit):
        if not hasattr(a, "review_answer"):
            a.review_answer = await _call(a, emit, "ask_user", {"questions": [{
                "id": "direction", "prompt": "Which direction should we take forward?",
                "options": options, "collect_option_reasons": True, "preselect": False,
            }]}, 1)
            await emit(BotEvent(t="delta", text="Direction review saved."))
        else:
            a.reopened_history = turn.history
            await emit(BotEvent(t="delta", text="Earlier direction review found."))

    agent.steps = steps
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            async with await browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True) as ctx:
                await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
                await ctx.add_init_script("localStorage.setItem('comfyart.lang','en')")
                page = await ctx.new_page()
                await page.goto(app_url + "?project=option-reasons&new=1")
                await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
                await page.locator(".lm-loader").wait_for(state="hidden")
                await page.keyboard.press("Escape")
                await page.locator(".ca-composer").get_by_text(agent.label, exact=True).wait_for()
                composer = page.locator(".ca-composer__input")
                await composer.fill("Compare our three archived design directions.")
                async with page.expect_response(lambda response: response.url.endswith("/send")) as send:
                    await composer.press("Enter")
                assert (await send.value).ok
                card = page.locator('[data-testid="question-dock"] .ca-q')
                await card.wait_for()
                assert await card.locator(".ca-q__opt[data-on]").count() == 0
                thumbnails = card.get_by_test_id("ask-option-thumb")
                await pw.expect(thumbnails).to_have_count(3)
                for thumb, expected in zip(await thumbnails.all(), expected_sha, strict=True):
                    await thumb.evaluate("e => e.decode()")
                    src = await thumb.get_attribute("src")
                    image = await page.request.get(urljoin(page.url, src))
                    assert image.ok and sha256(await image.body()).hexdigest() == expected

                await card.locator(".ca-q__opt").get_by_text(LABELS[1], exact=True).tap()
                await card.get_by_text("Option reasons (optional)", exact=True).tap()
                for label, note in zip(LABELS, NOTES.values(), strict=True):
                    await card.get_by_role("textbox", name=label, exact=True).fill(note)
                if captures:
                    await page.screenshot(path=Path(captures) / "review-before-submit.png")
                async with page.expect_response(lambda response: response.url.endswith("/answer")) as pending:
                    await card.locator(".ca-q__submit").tap()
                response = await pending.value
                assert response.status == 202
                assert response.request.post_data_json["answers"]["direction"] == {
                    "selected": ["b"], "option_reasons": NOTES,
                }
                await page.get_by_text("Direction review saved.", exact=True).wait_for()
                assert agent.review_answer["answers"]["direction"]["option_reasons"] == NOTES

                chat_url, ask_path = response.url.rsplit("/asks/", 1)
                original_chat = await page.request.get(chat_url)
                title = (await original_chat.json())["chat"]["title"]
                url = page.url
                await page.close()
                ws_forward.clear()
                page = await ctx.new_page()
                await page.goto(url)
                await page.get_by_title("Chat History", exact=True).tap()
                await page.locator(".ca-history__item").filter(has_text=title).tap()
                bubble = page.get_by_test_id("ask-answer-bubble")
                await pw.expect(bubble).to_contain_text("Selected " + LABELS[1])
                await pw.expect(bubble).to_contain_text("Passed over " + LABELS[0])
                await pw.expect(bubble).to_contain_text("Passed over " + LABELS[2])
                for note in NOTES.values():
                    await pw.expect(bubble).to_contain_text(note)
                assert await page.locator('[data-testid="question-dock"] .ca-q').count() == 0
                saved_chat = await page.request.get(chat_url)
                records = (await saved_chat.json())["messages"]
                saved, = (b for row in records for b in row["blocks"] if b.get("type") == "ask")
                assert saved["ask_id"] == ask_path.split("/", 1)[0]
                assert saved["questions"][0]["options"] == options
                assert saved["answers"]["direction"]["option_reasons"] == NOTES
                for option, expected in zip(saved["questions"][0]["options"], expected_sha, strict=True):
                    image = await page.request.get(urljoin(page.url, option["image_url"]))
                    assert image.ok and sha256(await image.body()).hexdigest() == expected
                if captures:
                    await page.screenshot(path=Path(captures) / "review-reopened.png")

                composer = page.locator(".ca-composer__input")
                await composer.fill("Use the earlier review without doing any generation.")
                await composer.press("Enter")
                await page.get_by_text("Earlier direction review found.", exact=True).wait_for()
                history = "\n".join(item.get("text", "") for item in agent.reopened_history)
                for note in NOTES.values():
                    assert note in history
                assert "Historical user option review; no new action or approval" in history
                assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
