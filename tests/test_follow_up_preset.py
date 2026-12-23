import json
from types import SimpleNamespace

from ComfyArt.api import chat_store
from ComfyArt.bot import agent_loop
from ComfyArt.bot.skill_output import apply_generate

from conftest import wait_bot_done


async def test_follow_up_retains_template_until_skill_is_reselected(bot_client, fake_provider):
    skill_id = "packaging-design-director"
    template_prompt = "Show every packaging panel with fold lines."
    created = await bot_client.post(
        "/comfyart/bot/chats",
        json={"project": "packaging", "provider": fake_provider.id},
    )
    assert created.status == 200
    chat_id = (await created.json())["chat"]["id"]

    async def send(text, **selection):
        response = await bot_client.post(
            f"/comfyart/bot/chats/{chat_id}/send",
            json={"text": text, **selection},
        )
        assert response.status == 200
        return await wait_bot_done(bot_client, chat_id)

    await send(
        "Design a tea box",
        skill_id=skill_id,
        preset={"id": "panels", "prompt": template_prompt},
    )
    assert fake_provider.last_turn.user_text.count(template_prompt) == 1

    follow_up = "Make the lettering taller"
    saved = await send(follow_up)
    assert template_prompt not in fake_provider.last_turn.user_text
    assert template_prompt not in str(saved["messages"])
    user_blocks = [m["blocks"] for m in saved["messages"] if m["role"] == "user"]
    assert len(user_blocks) == 2
    assert user_blocks[-1] == [{"type": "text", "text": follow_up}]

    ctx = SimpleNamespace()
    messages = [{"role": "user", "content": follow_up}]
    agent_loop.bind_skill_selection(ctx, messages, chat_id)
    assert ctx.current_preset == "panels" and messages[0]["role"] == "assistant"
    assert template_prompt not in str(messages)
    assert json.loads(messages[0]["content"].split("\n", 1)[1])["total_images"] == 1
    args = apply_generate({}, current_skill=ctx.current_skill, current_preset=ctx.current_preset)
    assert (args["ratio"], args["width"], args["height"]) == ("16:9", 2048, 1152)

    await send("Start a new packaging design", skill_id=skill_id)
    assert agent_loop._selection_from_chat(chat_id) == (skill_id, "", skill_id)
    await send("Use my own skill", skill_id="custom-box", skill="包装设计", preset={"id": "gold"})
    assert agent_loop._selection_from_chat(chat_id) == ("custom-box", "", "custom-box")


def test_staged_template_ignores_queued_selections_and_resume_keeps_its_own_run(monkeypatch):
    chip = {"type": "skill", "skill_id": "brand-identity-director", "preset_id": "tech"}
    rows = [{"role": "user", "blocks": [chip]}]
    for role, status in (("user", "queued"), ("user", "aborted"), ("assistant", "done")):
        rows.append({"role": role, "status": status, "blocks": [{**chip, "preset_id": "pet"}]})
    monkeypatch.setattr(chat_store, "list_messages", lambda cid: rows)
    ctx = SimpleNamespace()
    messages = [{"role": "user", "content": "Continue"}]
    agent_loop.bind_skill_selection(ctx, messages, "chat")
    plan = json.loads(messages[0]["content"].split("\n", 1)[1])
    assert plan["preset"] == "tech" and plan["total_images"] == 4
    assert len(plan["stages"]) == 2 and "stage" not in plan
    checkpoint = {"current_skill": ctx.current_skill, "current_preset": ctx.current_preset}
    rows[1]["status"] = "done"
    assert agent_loop._selection_from_chat("chat")[1] == "pet"
    resumed = SimpleNamespace()
    agent_loop.bind_skill_selection(resumed, messages, "chat", checkpoint=checkpoint)
    assert resumed.current_preset == "tech" and len(messages) == 2


def test_new_chip_without_a_template_clears_an_older_lock():
    start = "Use the ComfyArt skill 'brand-identity-director' for this task"
    messages = [{"role": "user", "content": start + "\nOutput lock: template=tech"},
                {"role": "user", "content": start}]
    assert not agent_loop.current_preset_from_messages(messages)


async def test_style_only_template_survives_for_resend_without_becoming_a_plan(bot_client, fake_provider):
    chat = chat_store.create_chat(user="default", project="waves", provider=fake_provider.id)
    sid = "motion-poster-generator"
    for key in ("t2", "not a valid key"):
        response = await bot_client.post(f"/comfyart/bot/chats/{chat['id']}/send", json={
            "text": "Keep the type still", "skill_id": sid,
            "preset": {"id": key, "prompt": "Keep both frames aligned."},
        })
        assert response.status == 200
        saved = await wait_bot_done(bot_client, chat["id"])
        user = [m for m in saved["messages"] if m["role"] == "user"][-1]
        chip = next(b for b in user["blocks"] if b["type"] == "skill")
        assert chip.get("preset_id") == ("t2" if key == "t2" else None)
        assert "Keep both frames aligned." not in str(user["blocks"])
        assert agent_loop._selection_from_chat(chat["id"]) == (sid, "", sid)


def test_read_scopes_template_to_its_skill_even_when_another_id_is_supplied():
    ctx = SimpleNamespace(current_skill="brand-identity-director", current_preset="geometric")
    read = {"action": "read", "name": "Brand Identity", "preset": "pet"}
    assert agent_loop.autofill_skill_read(ctx, "skill", read)["preset"] == "geometric"
    other = {**read, "id": "motion-poster-generator"}
    assert "preset" not in agent_loop.autofill_skill_read(ctx, "skill", other)
    assert other["preset"] == "pet"
    ctx.current_skill = "local-a"
    assert "preset" not in agent_loop.autofill_skill_read(ctx, "skill", {"action": "read", "name": "local-b"})


def test_resumed_resource_pages_keep_chip_id_even_when_another_bundle_has_that_name(monkeypatch):
    chip = {"type": "skill", "skill_id": "alpine", "name": "Field Guide"}
    monkeypatch.setattr(chat_store, "list_messages", lambda cid: [{"role": "user", "blocks": [chip]}])
    ctx = SimpleNamespace(run_id="r", store=None, skill_autofills=0)
    agent_loop.bind_skill_selection(ctx, [{"role": "user", "content": "Continue"}], "chat")
    read = {"action": "read", "path": "references/route.md"}
    assert agent_loop.autofill_skill_read(ctx, "skill", read) == {**read, "id": "alpine"}

    checkpoint = vars(ctx).copy()
    chip.update(skill_id="coast", name="alpine")
    agent_loop.bind_skill_selection(ctx, [], "chat", checkpoint=checkpoint)
    page = {"action": "resources", "offset": 2, "limit": 2}
    assert agent_loop.autofill_skill_read(ctx, "skill", page) == {**page, "id": "alpine"}
    other = {**page, "id": "coast"}
    assert agent_loop.autofill_skill_read(ctx, "skill", other) == other

    del checkpoint["current_skill_id"]
    agent_loop.bind_skill_selection(ctx, [], "chat", checkpoint=checkpoint)
    assert agent_loop.autofill_skill_read(ctx, "skill", read) == {**read, "name": "alpine"}
