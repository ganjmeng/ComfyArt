from types import SimpleNamespace

import pytest

from ComfyArt.api.mcp_tools import bot_tools, canvas


def view(filename):
    return f"/api/view?filename={filename}.png&subfolder=comfyart&type=input"


def done(job, **overrides):
    return {"id": job, "status": "done", "placed": True,
            "urls": [view(job)], **overrides}


@pytest.fixture
def ask(monkeypatch, tmp_path):
    images = tmp_path / "input" / "comfyart"
    images.mkdir(parents=True, exist_ok=True)
    for filename in ("wanted", "other", "conflict"):
        (images / f"{filename}.png").touch()
    state = SimpleNamespace(image_jobs={})
    cards = []

    async def capture(chat_id, turn, spec):
        cards.append(spec)
        return {"status": "expired"}

    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: ("chat", state))
    monkeypatch.setattr(bot_tools, "_active_skill", lambda chat_id: "")
    monkeypatch.setattr(bot_tools, "_await_ask", capture)

    async def run(results, *, multi=False, submit=None, **option_fields):
        async def dispatch(action, *a, **kw):
            if action == "wait_generation":
                return {"results": results}
            assert action == "generate_image"
            return submit if submit is not None else {"ids": ["wanted", "other"]}

        monkeypatch.setattr(canvas, "submit_command", dispatch)
        monkeypatch.setattr(canvas, "select_model", lambda *a, **kw: None)
        monkeypatch.setattr(canvas, "bot_turn_state", bot_tools.bot_turn_state)
        await canvas._relay_run("generate_image", {"prompt": "preview"}, "", 10)
        await canvas._wait_generation({"ids": [row["id"] for row in results]})

        question = {"id": "pick", "prompt": "Pick a preview", "options": [
            {"id": "first", "label": "First", **option_fields},
            {"id": "second", "label": "Second", "image_url": view("legacy")},
        ]}
        await bot_tools.ask_user({"questions": [question]} if multi else question)
        return (cards[-1]["questions"][0] if multi else cards[-1])["options"]

    return run, cards


@pytest.mark.parametrize("multi", [False, True])
async def test_thumbnail_resolves_by_job_id_and_preserves_legacy_url(ask, multi):
    run, _ = ask
    rows = [done("other"), done("wanted", status="running"), done("wanted", prompt="x" * 6000), done("wanted")]
    options = await run(rows, multi=multi, image_job_id="wanted")
    assert options[0]["image_job_id"] == "wanted" and "image_job_id" not in options[1]
    assert [option["image_url"] for option in options] == [view("wanted"), view("legacy")]


@pytest.mark.parametrize("results,extra", [
    ([done("other")], {}),
    ([done("wanted", delivered=2)], {}),
    ([done("wanted", status="error")], {}),
    ([done("wanted", placed=False)], {}),
    ([done("wanted", job_id="other")], {}),
    ([done("wanted", urls=[view("missing")])], {}),
    ([done("wanted", urls=[view("wanted") + "&filename=other.png"])], {}),
    ([done("wanted"), done("wanted", urls=[view("conflict")])], {}),
    ([done("wanted", urls=[view("one"), view("two")])], {}),
    ([done("wanted", urls=["https://example.com/preview.png"])], {}),
    ([done("wanted")], {"image_url": view("legacy")}),
])
async def test_invalid_job_thumbnail_raises_before_asking(ask, results, extra):
    run, cards = ask
    with pytest.raises(ValueError):
        await run(results, image_job_id="wanted", **extra)
    assert not cards


@pytest.mark.parametrize("submit", [
    {"ids": ["other"]},  # The wait returned a job from an earlier turn.
    {"ids": ["wanted"], "submitted": False},
    {"ids": ["wanted"], "status": "unknown"},
    {"ids": ["wanted"], "cancelled": True},
])
async def test_wait_cannot_authorize_an_unsubmitted_thumbnail(ask, submit):
    run, cards = ask
    with pytest.raises(ValueError, match="single-image job id"):
        await run([done("wanted")], submit=submit, image_job_id="wanted")
    assert not cards


async def test_wait_result_does_not_follow_a_turn_switch(monkeypatch):
    before, after = SimpleNamespace(image_jobs={}), SimpleNamespace(image_jobs={})
    before.image_jobs["old"] = ""
    monkeypatch.setattr(canvas, "bot_turn_state", lambda: ("chat", before))

    async def wait(*a, **kw):
        monkeypatch.setattr(canvas, "bot_turn_state", lambda: ("chat", after))
        return {"results": [done("old")]}

    monkeypatch.setattr(canvas, "submit_command", wait)
    await canvas._wait_generation({"ids": ["old"]})
    assert before.image_jobs == {"old": ""} and not after.image_jobs


@pytest.mark.parametrize("selection", ["run", "always", "during_submit"])
async def test_old_approval_does_not_resume_a_replaced_turn(monkeypatch, selection):
    before, after = SimpleNamespace(image_jobs={}), SimpleNamespace(image_jobs={})
    current = before
    calls = []
    for module in (canvas, bot_tools):
        monkeypatch.setattr(module, "bot_turn_state", lambda: ("chat", current))
    monkeypatch.setattr(bot_tools.chat_store, "get_chat", lambda _: {"run_mode": "ask"})
    monkeypatch.setattr(bot_tools.bot_asks, "take_run_approval_answer", lambda *_: None)
    monkeypatch.setattr(bot_tools.chat_store, "update_chat",
                        lambda *a, **kw: pytest.fail("changed the new turn's run mode"))

    async def answer(*args, **kwargs):
        nonlocal current
        if selection != "during_submit":
            current = after
        return {"status": "answered", "selected": ["always" if selection == "always" else "run"]}

    async def submit(action, *args, **kwargs):
        nonlocal current
        calls.append(action)
        current = after
        return {"ids": ["wanted"]}

    monkeypatch.setattr(bot_tools, "_await_ask", answer)
    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "select_model", lambda *a, **kw: None)
    result = await canvas.TOOLS["generate_image"]["handler"]({"prompt": "preview"})
    assert current is after and not before.image_jobs and not after.image_jobs
    if selection == "during_submit":
        assert calls == ["generate_image"]
    else:
        assert not calls and result["cancelled"] and result["started"] is False
