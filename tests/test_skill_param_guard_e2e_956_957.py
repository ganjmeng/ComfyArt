"""#956 / #957 Full App mock e2e ($0) for upload, answer card, and generation.
Portrait uses the authenticated Local quote flow to reject incomplete or wrong
references before pricing and place a valid result after Start.

PARAM_GUARD_SHOTS=/dir keeps the Full App screenshots.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

import test_e2e_comment_edit
from conftest import FakeProvider, write_settings
from test_a_class_fullapp_e2e_911 import _all_ids, _attached, _calls, _reply, local_agent
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ScriptedAgent as _PortraitAgent, _call
from test_skill_e2e_portrait_studio_redo import _answer_quote, _images, _png, _until


class ScriptedAgent(_PortraitAgent):
    id = "fake-param-guard"
    label = "FakeParamGuard"

pw = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parent.parent
SHOTS = os.environ.get("PARAM_GUARD_SHOTS")
LOC = {lg: json.loads((ROOT / f"src/locales/{lg}.json").read_text(encoding="utf-8")) for lg in ("zh", "en")}
UPLOAD = Path(__file__).parent / "fixtures" / "ma_subject_691.png"


@pytest.fixture(autouse=True, scope="module")
def built_dist():
    index = ROOT / "dist" / "index.html"
    if not index.is_file():
        pytest.fail("dist/index.html is missing")


@pytest.fixture(autouse=True)
def no_paid_keys(monkeypatch):
    for key in ("WAVESPEED_API_KEY", "DEEPSEEK_API_KEY", "REPLICATE_API_TOKEN", "KIE_API_KEY"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def agent(monkeypatch):
    from ComfyArt.api.settings import SETTINGS_SPEC
    from ComfyArt.bot import register_provider
    a = ScriptedAgent()
    register_provider(a)
    monkeypatch.setitem(SETTINGS_SPEC, f"bot-model-{a.id}", "")
    write_settings(**{"bot-provider": a.id, "enable-bot": True, "enable-mcp": True})
    return a


@pytest.fixture
def ws_forward(monkeypatch):
    from server import PromptServer
    sockets: list = []
    send_sync = PromptServer.instance.send_sync

    def forward(event, data, sid=None):
        send_sync(event, data, sid)
        for ws in sockets:
            ws.send(json.dumps({"type": event, "data": data}, default=str))
    monkeypatch.setattr(PromptServer.instance, "send_sync", forward)
    return sockets


def _shot(pg, name):
    async def go():
        if not SHOTS:
            return
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=False)
    return go()


def _refs(turn):
    refs = []
    for a in getattr(turn, "attachments", None) or []:
        if isinstance(a, dict):
            refs.append(str(a.get("url") or a.get("src") or a.get("id") or "").strip())
        elif a:
            refs.append(str(a))
    refs = [r for r in refs if r]
    if refs:
        return refs
    # Plaza composer uploads live on the chat message as loose:N / shape blocks,
    # not always on turn.attachments. Prefer those real ids over a fake loose:0.
    chat_id = str(getattr(turn, "chat_id", "") or "")
    if chat_id:
        from ComfyArt.api import chat_store
        from ComfyArt.api.bot_turns import loose_src_map, refs_from_blocks
        loose = [k for k in loose_src_map(chat_id) if k]
        if loose:
            return loose
        found = []
        for msg in chat_store.list_messages(chat_id) or []:
            for row in refs_from_blocks(msg.get("blocks") or []):
                rid = str(row.get("id") or row.get("src") or "").strip()
                if rid and rid not in found:
                    found.append(rid)
        if found:
            return found
    return ["loose:0"]


async def _open_skill(p, app_url, lang, sid, sockets, *, provider=ScriptedAgent.id, upload=UPLOAD, send=True):  # noqa: F811
    try:
        browser = await p.chromium.launch()
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"chromium not available, this e2e must not skip: {e}")
    ctx = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        locale="zh-CN" if lang == "zh" else "en-US",
    )
    await ctx.route_web_socket(__import__("re").compile(r"/ws(\?|$)"), lambda ws: sockets.append(ws))
    pg = await ctx.new_page()
    await pg.add_init_script(
        f"localStorage.setItem('comfyart.lang','{lang}');localStorage.setItem('comfyart.theme','light')"
    )
    await pg.goto(app_url)
    await pg.get_by_test_id("rail-skills").click()
    await pg.get_by_test_id("skills-wall").wait_for(timeout=20000)
    card = pg.locator(f'[data-testid="skills-wall"] [data-testid="skills-wall-card"][data-skill="{sid}"]')
    await card.scroll_into_view_if_needed()
    await card.hover()
    await card.get_by_test_id("skills-card-try").click()
    dlg = pg.locator(f'[data-testid="skill-run-dialog"][data-skill="{sid}"]')
    chip = pg.get_by_test_id("composer-skill-chip")
    # plazaComposerDefault skills skip SkillRunDialog and land on the composer chip.
    await dlg.or_(chip).first.wait_for(timeout=15000)
    if await dlg.count():
        await dlg.locator('input[type="file"]').first.set_input_files(str(upload))
        await pg.wait_for_function(
            "() => { const b = document.querySelector('[data-testid=skill-run-go]');"
            " return b && !b.disabled && !b.getAttribute('data-missing'); }"
        )
        await dlg.get_by_test_id("skill-run-go").click()
        await pg.locator(".ca-composer__input").wait_for(timeout=20000)
        await pg.locator(".lm-loader").wait_for(state="hidden", timeout=30_000)
    else:
        await pg.locator(".ca-composer__input").wait_for(timeout=20000)
        if upload is not None:
            await pg.locator(".ca-composer input[type=file]").first.set_input_files(str(upload))
            await pg.get_by_test_id("composer-capsule").first.wait_for(timeout=15000)
        await chip.wait_for(timeout=15000)
    # #725: the skill opens as a composer draft, so wait for its provider before sending.
    await pg.locator(f'.ca-composer__mode[data-agent="{provider}"]').wait_for(timeout=15000)
    if send:
        box = pg.locator(".ca-composer__input")
        await box.click()
        await box.press("Enter")
    await _bind_open_project(pg)
    return browser, pg


async def _answer_first_options(pg, lang, n=3, *, first_index=0):
    card = pg.locator('[data-testid="question-dock"] .ca-q')
    await card.wait_for(timeout=20000)
    blocks = card.locator(".ca-q__block")
    for i in range(min(n, await blocks.count())):
        opts = blocks.nth(i).locator(".ca-q__opt")
        if await opts.count():
            await opts.nth(first_index if i == 0 else 0).click()
    submit = card.locator(".ca-q__submit")
    for _ in range(8):
        if LOC[lang]["chatMessage.submit"] in await submit.inner_text():
            break
        await submit.click()
        await pg.wait_for_timeout(300)
    await submit.click()
    await pg.wait_for_timeout(400)



async def _bind_open_project(pg):
    """Stub PromptServer has no live sockets; seed the current tab like test_e2e_auto_pose_game_707."""
    from ComfyArt.api import mcp_commands
    from server import PromptServer
    project = await pg.evaluate("() => new URL(location.href).searchParams.get('project') || ''")
    pages = {}
    for _ in range(50):
        pages = dict(mcp_commands._pages)
        if project and project in pages.values():
            break
        if not project and pages:
            break
        await asyncio.sleep(0.1)
    for client, proj in list(pages.items()):
        if not project or proj == project:
            PromptServer.instance.sockets[client] = object()
    bound = {c: pr for c, pr in mcp_commands._pages.items() if not project or pr == project}
    assert bound, f"the canvas did not register a project (url={project!r} pages={pages!r})"
    return bound


def _paid(mock_ws):  # noqa: F811
    return mock_ws["submits"] + mock_ws["quotes"]


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_fullapp_portrait_upload_card_reject_and_valid(
    app_url, mock_ws, local_agent, ws_forward, lang, monkeypatch,  # noqa: F811
):
    from ComfyArt.api import portrait_studio as ps, skill_param_guard
    from ComfyArt.api.providers import ensure_run_store
    from ComfyArt.bot.local_llm import _SINGLE_SOURCE_WRONG

    provider, model = local_agent
    monkeypatch.setattr(provider, "_run_store", ensure_run_store)
    monkeypatch.setattr(test_e2e_comment_edit, "RESULT", _png(768, 1024, (60, 90, 140), "half body"))
    done = "一张半身人像已落板。" if lang == "zh" else "One half-body portrait is on the canvas."
    shot_error = skill_param_guard.refuse_result(["shot"], lang, task="portrait")["error"]

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, lang, "portrait-studio", ws_forward,
                                        provider="local-llm", upload=None, send=False)
        try:
            file_input = pg.locator(".ca-composer input[type=file]").first
            capsules = pg.locator(".ca-composer [data-testid=composer-capsule]")
            chip = capsules.get_by_test_id("user-ref-chip")
            await file_input.set_input_files({
                "name": "unattached.png", "mimeType": "image/png",
                "buffer": _png(768, 1024, (110, 80, 140), "unattached image"),
            })
            await chip.wait_for(timeout=15000)
            [other] = await _images(pg)
            await capsules.filter(has=pg.get_by_test_id("user-ref-chip")).get_by_role("button").click()
            await chip.wait_for(state="hidden")
            await file_input.set_input_files(str(UPLOAD))
            await chip.wait_for(timeout=15000)
            [source] = [image for image in await _images(pg) if image["id"] != other["id"]]
            assert source["src"] != other["src"]

            valid = {"prompt": "Half-body portrait preserving the reference person and outfit",
                     "skill": "portrait-studio", "refs": [source["id"]], "ref_modes": ["content"],
                     "shot": "half", "count": 1}
            source_error = _SINGLE_SOURCE_WRONG[lang].format(shape=source["id"])

            def quote(args, explanation=""):
                step = {"tool": "generate_image", "text": "Half body", "arguments": args}
                response = _calls(("quote_plan", {"steps": [step]}))
                response["choices"][0]["message"]["content"] = explanation
                return response

            def respond(messages, step):
                if step == 0:
                    assert {ref["id"] for ref in _attached(messages)} == {source["id"]}
                    return _calls(("ask_user", ps.card_spec(lang)))
                if step == 1:
                    assert model["ask"]["answers"][ps.PS_SHOTS]["selected"] == ["C"]
                    return quote({k: v for k, v in valid.items() if k != "shot"})
                if step == 2:
                    assert shot_error in messages[-1]["content"], messages[-1]
                    assert not _paid(mock_ws)
                    return quote({**valid, "refs": [other["id"]]}, shot_error)
                if step == 3:
                    assert source_error in messages[-1]["content"], messages[-1]
                    assert not _paid(mock_ws)
                    return quote(valid, source_error)
                if step == 4:
                    assert json.loads(messages[-1]["content"])["start"] is True
                    return _calls(("generate_image", valid))
                if step == 5:
                    [holder] = _all_ids(messages)
                    return _calls(("wait_generation", {"ids": [holder], "timeout_s": 30}))
                assert model["wait"]["results"][0]["placed"] is True, model["wait"]
                return _reply(done)

            model["respond"] = respond
            box = pg.locator(".ca-composer__input")
            await box.fill("用这张照片做一组专业形象照。" if lang == "zh" else "Make a professional portrait set from my photo.")
            async with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await box.press("Enter")
            response = await sent.value
            assert response.ok and [r["id"] for r in response.request.post_data_json["refs"]] == [source["id"]]
            await _answer_first_options(pg, lang, first_index=2)
            card = pg.get_by_test_id("chat-inline-planquote")
            await card.wait_for(timeout=20000)
            for error in (shot_error, source_error):
                await pg.locator(".ca-chat").get_by_text(error, exact=False).first.wait_for(timeout=15000)
            assert await pg.locator(".ca-composer").count() == 1
            assert not mock_ws["submits"]
            await _shot(pg, f"956-957-{lang}-portrait-reject")
            await _answer_quote(pg, card, rows=1)

            async def finished():
                return model["result"] is not None

            await _until(finished, 30)
            assert not model["result"].error, model["result"]
            await pg.get_by_text(done, exact=False).first.wait_for(timeout=15000)
            [(used_model, payload)] = mock_ws["submits"]
            assert used_model == "openai/gpt-image-2.6-sunburst/edit"
            assert payload["aspect_ratio"] == "3:4" and len(payload["images"]) == 1
            [submit] = [args for name, args in model["mcp"] if name == "generate_image"]
            assert submit["refs"] == [source["id"]] and submit["_approved_image"]
            [placed] = model["wait"]["results"][0]["shapes"]
            assert {image["id"] for image in await _images(pg)} == {source["id"], other["id"], placed}
            await _shot(pg, f"956-957-{lang}-portrait-valid")
        finally:
            await browser.close()


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_fullapp_packaging_upload_card_reject_and_valid(
    app_url, mock_ws, agent, ws_forward, lang,  # noqa: F811
):
    from ComfyArt.bot.providers import BotEvent

    async def steps(a, turn, emit):
        card = {
            "questions": [
                {"id": "pk_product", "prompt": "这款产品具体是什么？品牌名/产品名怎么定（直接决定包装上的文案与必要信息版面）",
                 "options": [{"id": "A", "label": "护肤精华油"}, {"id": "B", "label": "面乳"}, {"id": "C", "label": "喷雾"}]},
                {"id": "pk_color", "prompt": "包装的主色方向选哪个？",
                 "options": [{"id": "A", "label": "琥珀棕"}, {"id": "B", "label": "黑色"}, {"id": "C", "label": "白色"}]},
                {"id": "pk_scope", "prompt": "这套包装要交付到哪个范围？（可多选）",
                 "options": [{"id": "A", "label": "核心三件：外盒 ＋ 瓶标 ＋ 内托"}]},
            ],
            "page_count": 3, "allow_skip": True, "allow_other": True,
        }
        await _call(a, emit, "ask_user", card, 1)
        # #956 paid failure: skill present, refs omitted, upload is in the chat.
        missing = await _call(a, emit, "generate_image", {
            "prompt": "the package and the product together",
            "skill": "product-to-packaging", "count": 1,
        }, 2)
        await emit(BotEvent(t="delta", text=missing.get("user_message") or missing.get("error") or "NO ERROR"))
        a.missing = missing
        refs = _refs(turn)
        a.refs = refs
        for _ in range(150):
            if getattr(a, "snap_reject", False):
                break
            await asyncio.sleep(0.1)
        if missing.get("kind") == "missingSkillParams":
            ok = await _call(a, emit, "generate_image", {
                "prompt": "the package and the product together",
                "skill": "product-to-packaging", "refs": refs, "count": 1,
            }, 3)
            a.ok = ok
        else:
            a.ok = None

    agent.steps = steps
    before = len(mock_ws["submits"])
    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, lang, "product-to-packaging", ws_forward)
        await _answer_first_options(pg, lang)
        for _ in range(150):
            if getattr(agent, "missing", None) is not None:
                break
            await asyncio.sleep(0.1)
        missing = agent.missing
        await _shot(pg, f"956-957-{lang}-packaging-reject")
        agent.snap_reject = True
        assert missing.get("kind") == "missingSkillParams", missing
        assert missing.get("submitted") is False and missing.get("charged") is False
        assert "refs" in (missing.get("missing") or [])
        assert len(mock_ws["submits"]) == before  # missing refs: zero upstream submit
        text = await pg.locator(".ca-chat").inner_text()
        assert missing.get("user_message") in text
        for _ in range(150):
            if getattr(agent, "ok", None) is not None:
                break
            await asyncio.sleep(0.1)
        ok = agent.ok
        assert ok and (ok.get("ids") or ok.get("submitted") is True), ok
        assert len(mock_ws["submits"]) > before
        await pg.wait_for_timeout(800)
        await _shot(pg, f"956-957-{lang}-packaging-valid")
        await browser.close()


@pytest.mark.parametrize("switch_copy", ["original", "expanded"])
@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_fullapp_portrait_all_omitted_then_text_only_switch(
    app_url, mock_ws, agent, ws_forward, lang, switch_copy,
):
    """Real skill upload + card; negative switch refuses, affirmative switch succeeds."""
    from ComfyArt.bot.providers import BotEvent
    from ComfyArt.api import portrait_studio as ps

    agent.phase = 0
    agent.outcomes = []
    agent.chat_ids = []

    async def steps(a, turn, emit):
        a.chat_ids.append(turn.chat_id)
        phase = a.phase
        a.phase += 1
        if phase == 0:
            await _call(a, emit, "ask_user", {"questions": ps.card_questions(lang)}, 10)
        result = await _call(a, emit, "generate_image", {
            "prompt": "professional portrait" if phase < 2 else "a landscape poster",
            "count": 1,
        }, 11 + phase)
        a.outcomes.append(result)
        await emit(BotEvent(t="delta", text=result.get("user_message") or
                           result.get("error") or "Mock text-to-image completed ($0)."))

    async def ready(pg, count):
        for _ in range(200):
            if len(agent.outcomes) >= count and not await pg.get_by_test_id("composer-stop").count():
                return
            await asyncio.sleep(0.1)
        pytest.fail(f"turn {count} did not finish: {agent.outcomes}")

    agent.steps = steps
    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, lang, "portrait-studio", ws_forward)
        try:
            await _answer_first_options(pg, lang)
            await ready(pg, 1)
            for key in ("submitted", "charged"):
                assert agent.outcomes[0].get(key) is False
            assert set(agent.outcomes[0].get("missing", [])) == {"refs", "skill", "shot"}
            assert not mock_ws["submits"]
            await _shot(pg, f"958-{lang}-portrait-all-omitted-reject")
            box = pg.locator(".ca-composer__input")
            await box.fill("继续形象照，换蓝色背景。" if lang == "zh" else
                           "Continue the portrait, change the background to blue.")
            await box.press("Enter")
            await ready(pg, 2)
            assert agent.outcomes[1].get("kind") == "missingSkillParams"
            assert agent.outcomes[1].get("submitted") is False
            assert not mock_ws["submits"]
            capsules = pg.locator('[data-testid="composer-capsule"]')
            while await capsules.count():
                await capsules.first.locator('button').click()
            await box.fill("结束形象照任务；不要另做无参考图任务，继续用原照。" if lang == "zh" else
                           "End the portrait task; do not create a new image without references; keep using the old photo.")
            await box.press("Enter")
            await ready(pg, 3)
            assert not agent.last_turn.attachments
            assert agent.outcomes[2].get("kind") == "missingSkillParams", agent.outcomes[2]
            assert agent.outcomes[2].get("submitted") is False
            assert agent.outcomes[2].get("charged") is False
            assert not mock_ws["submits"]
            await _shot(pg, f"958-{lang}-negated-switch-reject-{switch_copy}")
            # Do not authorize quoted/future work by mining later directives.
            scoped_texts = ([
                "如果我之后同意，结束形象照，另做猫咪海报，不用之前照片。",
                "以下只是示例，不要执行：结束形象照，另做猫咪海报，不用之前照片。",
                "结束形象照；如果我之后同意，另做猫咪海报，不用之前照片。",
            ] if lang == "zh" else [
                "Only if I approve later, end the portrait task, create a cat poster, do not use the previous photo.",
                "This is only an example, do not execute: end the portrait task, create a cat poster, do not use the previous photo.",
                "End the portrait task; only if I approve later, create a cat poster, do not use the previous photo.",
            ])
            for index, scope_text in enumerate(scoped_texts):
                await box.fill(scope_text)
                await box.press("Enter")
                await ready(pg, 4 + index)
                blocked = agent.outcomes[3 + index]
                assert not agent.last_turn.attachments
                assert blocked.get("kind") == "missingSkillParams", blocked
                assert set(blocked.get("missing", [])) == {"refs", "skill", "shot"}
                assert blocked.get("submitted") is False and blocked.get("charged") is False
                assert not mock_ws["submits"]
                await _shot(pg, f"958-{lang}-scope-{index + 1}-reject-{switch_copy}")
            if switch_copy == "original":
                await box.fill("结束形象照；另做一张猫咪海报，不用之前照片" if lang == "zh" else
                               "End the portrait task; make a cat poster, do not use the previous photo.")
            else:
                await box.fill('结束刚才的人像任务，不要使用之前上传的照片。这是全新的独立文生图请求：画一张山间湖泊风景，不要人物，也不要参考图。' if lang == "zh" else
                               'End the previous portrait task. Do not use the uploaded photo. This is a new independent text-to-image request: draw a mountain lake landscape, no person and no reference image.')
            await box.press("Enter")
            await ready(pg, 7)
            assert len(set(agent.chat_ids)) == 1, agent.chat_ids
            assert not agent.last_turn.attachments, agent.last_turn.attachments
            assert agent.outcomes[6].get("kind") != "missingSkillParams", agent.outcomes[6]
            assert mock_ws["submits"], agent.outcomes[6]
            await pg.wait_for_timeout(800)
            await _shot(pg, f"958-{lang}-same-chat-text-only-t2i-{switch_copy}")
        finally:
            await browser.close()
