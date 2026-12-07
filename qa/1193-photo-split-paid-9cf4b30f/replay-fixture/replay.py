"""#46 native approval/lineage replay using the paid ComfyArt archive files over loopback."""
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward
from ask_card_pages import is_submit_label
from test_e2e_fullapp_982 import _add_flare_models

CASE = json.loads(Path(__file__).with_name("CASE.json").read_text())
PIN = json.loads(os.environ["PHOTO_SPLIT_PIN"])
ARCHIVE = Path(os.environ["PHOTO_SPLIT_ARCHIVE"])
OUT = Path(os.environ["PACKAGING_QA_OUT"])
SKILL = CASE["skill"]
COPY = CASE["custom"]
INDEPENDENT_RATIOS = "明确分割时可采用 7:5，但是这次选左右对半；海报用 3:4，先生成 9:16 的江岸源图"
PENDING_REPLY = "海报未落板，已保留源图。"
ROLES = ("source", "poster")
LABELS = ("江岸黄昏 · 9:16 示意源图", "北岸一号 · 3:4 对半抽象海报")
PROMPTS = (
    "One vertical 9:16 photographic scene of a riverside at dusk. Warm evening light, natural atmosphere, "
    "river, skyline and embankment. A clean scenic photograph used as an illustrative source for 北岸一号.",
    'One 3:4 vertical poster with an equal vertical split: preserve the referenced riverside dusk photograph '
    'on the left, make a purely geometric color-block collage on the right, and use the exact title "北岸一号" '
    'only. Sample warm colors from the source, exclude brand blue, and leave the typeface unspecified. '
    'No subtitle or promotional claims. Approved art direction: ' + COPY,
)


def intake_questions():
    return [{"id": row["id"], "prompt": row["prompt"], "options": [
        {"id": chr(65 + n), "label": label} for n, label in enumerate(row["labels"])],
        "page": 1, "allow_other": True, "placeholder": row["placeholder"], "preselect": False}
        for row in CASE["questions"]]


def answer_values(answers):
    return {key: {"selected": row.get("selected", []), "other_text": row.get("other_text", "")}
            for key, row in answers.items()}


ANSWERS = {"layout": {"selected": ["A"], "other_text": ""},
           "abstraction": {"selected": [], "other_text": COPY},
           "source": {"selected": ["B"], "other_text": ""}}


class PhotoSplit:
    def __init__(self):
        self.brief = CASE["brief"]
        self.phase = "skill"
        self.issued = []
        self.waited = {}
        self.read_pages = []
        self.requests = {}
        self.delivery_errors = {}

    def call(self, tool, arguments, phase):
        self.phase = phase
        self.issued.append({"name": tool, "args": arguments})
        result = shared._calls((tool, arguments))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"photo-split-{len(self.issued)}"
        return result

    def plan(self, statuses, phase):
        return self.call("update_plan", {"steps": [{"text": title, "status": status}
                                                    for title, status in zip(LABELS, statuses, strict=True)]}, phase)

    def quote(self, index, phase):
        role = ROLES[index]
        args = {"skill": SKILL, "ratio": CASE["assets"][role]["ratio"], "count": 1, "prompt": PROMPTS[index]}
        if index == 1:
            args.update(refs=self.waited["source"]["shapes"], ref_modes=["content"])
        self.requests[role] = args
        return self.call("quote_plan", {"steps": [{"text": LABELS[index], "tool": "generate_image", "arguments": args}]}, phase)

    def wait(self, messages, phase):
        content = messages[-1]["content"]
        try:
            latest = json.loads(content)
        except json.JSONDecodeError:
            latest = {"error": content}
        if not latest.get("ids"):
            role = "source" if phase == "plan_poster" else "poster"
            self.delivery_errors[role] = {"error": latest.get("error"), "submitted": False}
            return shared._reply("源图未提交，未启动海报。" if role == "source" else PENDING_REPLY)
        [holder] = latest["ids"]
        return self.call("wait_generation", {"ids": [holder]}, phase)

    def placed(self, messages, role):
        [result] = shared._last_tool_json(messages, "results")["results"]
        if not (result.get("placed") and result.get("generation_succeeded") and len(result.get("shapes", [])) == 1):
            self.delivery_errors[role] = {key: result[key] for key in (
                "status", "placed", "generation_succeeded", "error", "kind", "charged", "refunded", "size_info",
            ) if key in result}
            return False
        self.waited[role] = result
        return True

    def respond(self, messages):
        phase = self.phase
        if phase == "skill":
            assert self.brief in shared._messages_text(messages)
            return self.call("skill", {"action": "read", "id": SKILL}, "intake")
        if phase == "intake":
            page = json.loads(messages[-1]["content"])
            assert page["id"] == SKILL
            self.read_pages.append(page.get("content") or page["instructions"])
            if page.get("has_more"):
                return self.call("skill", {"action": "read", "id": SKILL, "offset": page["next_offset"]}, "intake")
            instructions = "".join(self.read_pages)
            assert all(term in instructions for term in ("ask_user", "quote_plan", "wait_generation", "ref_modes"))
            return self.call("ask_user", {"questions": intake_questions(), "page_count": 1, "preselect": False}, "plan_source")
        if phase == "plan_source":
            answer = shared._last_tool_json(messages, "answers")["answers"]
            assert answer_values(answer) == ANSWERS, answer
            return self.plan(("active", "pending"), "source_quote")
        if phase == "source_quote":
            return self.quote(0, "source_submit")
        if phase == "source_submit":
            return self.call("generate_image", self.requests["source"], "source_wait")
        if phase == "source_wait":
            return self.wait(messages, "plan_poster")
        if phase == "plan_poster":
            if not self.placed(messages, "source"):
                return shared._reply("源图未落板，未启动海报。")
            return self.plan(("done", "active"), "poster_quote")
        if phase == "poster_quote":
            return self.quote(1, "poster_submit")
        if phase == "poster_submit":
            return self.call("generate_image", self.requests["poster"], "poster_wait")
        if phase == "poster_wait":
            return self.wait(messages, "plan_done")
        if phase == "plan_done":
            if not self.placed(messages, "poster"):
                return shared._reply(PENDING_REPLY)
            return self.plan(("done", "done"), "done")
        assert phase == "done", phase
        self.phase = "closed"
        return shared._reply("已落板一张「北岸一号」3:4 对半海报。左侧以江岸黄昏示意图为来源，右侧为几何色块。源图保留供核对。")


@pytest.fixture(autouse=True)
def mount_archives(monkeypatch):
    assert CASE["brief"] in (ARCHIVE / "notes.txt").read_text()
    assert COPY in (ARCHIVE / "turn2-notes.txt").read_text()
    media = {}
    for role, item in CASE["assets"].items():
        data = (ARCHIVE / "originals" / item["filename"]).read_bytes()
        assert sha256(data).hexdigest() == item["sha256"]
        with Image.open(BytesIO(data)) as decoded:
            assert decoded.format == "PNG" and list(decoded.size) == item["pixels"]
        media[role] = data
    _add_flare_models(monkeypatch)
    monkeypatch.setattr(shared, "Script", PhotoSplit, raising=False)

    def result(_model, body):
        refs = body.get("images") or ([body["image"]] if body.get("image") else [])
        role = {("9:16", 0): "source", ("3:4", 1): "poster"}.get((body.get("aspect_ratio"), len(refs)))
        if role:
            return media[role], {"role": role, "pixels": CASE["assets"][role]["pixels"]}
        return None

    monkeypatch.setattr(shared, "mounted_result", result, raising=False)


async def answer_intake(page, mock_ws, shots):
    ask = await shared.wait_dock(page, timeout=18000)
    snap = await shared.read_page(ask)
    assert snap["block_count"] == 3 and snap["scroll_card"] is not None, snap
    assert snap["selected"] == [0, 0, 0] and all(snap["placeholders"]), snap
    assert [row[:3] for row in snap["labels"]] == [row["labels"] for row in CASE["questions"]]
    inputs = ask.locator(".ca-q__block input.ca-q__input")
    assert await inputs.count() == 3
    assert [await inputs.nth(n).is_editable() for n in range(3)] == [True, True, True]
    assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
    if shots:
        await ask.screenshot(path=str(OUT / "01-question-pending.png"))
    blocks = ask.locator(".ca-q__block")
    await blocks.nth(0).get_by_role("button", name=CASE["questions"][0]["labels"][0], exact=False).click()
    await inputs.nth(1).fill(COPY)
    await blocks.nth(2).get_by_role("button", name=CASE["questions"][2]["labels"][1], exact=False).click()
    assert await inputs.nth(1).input_value() == COPY
    assert (await shared.read_page(ask))["selected"] == [1, 1, 1]
    body = ask.get_by_test_id("question-body")
    await body.evaluate("el => { el.scrollTop = el.scrollHeight }")
    submit = ask.locator(".ca-q__submit")
    assert is_submit_label(await submit.inner_text()) and await submit.is_enabled()
    if shots:
        await ask.screenshot(path=str(OUT / "02-answers-filled.png"))
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
        await submit.click()
    answer = await posted.value
    actual = answer_values(answer.request.post_data_json["answers"])
    assert answer.status == 202 and actual == ANSWERS, actual
    return {"native_http": answer.status, "question_count": 3, "initial_selection_counts": snap["selected"],
            "editable_fields": 3, "answers": actual}


async def approve_quote(page, chat, role, decision, shots):
    card = await shared.wait_card(page, chat)
    [quote] = shared.pending_quote(chat)
    [row] = quote["lines"]
    assert LABELS[ROLES.index(role)] in row["text"] and row["source"] == "quote", row
    if shots:
        await card.screenshot(path=str(OUT / f"quote-{role}.png"))
    if decision == "start":
        native = await shared.confirm(page, card, quote["ask_id"])
        assert native["body"]["selected"] == ["start"]
    else:
        async with page.expect_response(lambda r: r.request.method == "POST"
                                        and r.url.endswith(f"/{quote['ask_id']}/answer")) as posted:
            await card.get_by_test_id("chat-inline-confirm-cancel").click()
        response = await posted.value
        assert response.status == 202 and response.request.post_data_json["selected"] == ["cancel"]
    await card.wait_for(state="hidden", timeout=10000)
    return {"role": role, "rows": 1, "decision": decision, "native_http": 202,
            "quoted_total_fixture_credits": quote["total"]}


async def verify_canvas_bytes(page, shape, role):
    expected = CASE["assets"][role]
    response = await page.request.get(urljoin(page.url, shape["src"]))
    assert response.ok
    data = await response.body()
    assert sha256(data).hexdigest() == expected["sha256"]
    with Image.open(BytesIO(data)) as decoded:
        assert list(decoded.size) == shape["pixels"] == expected["pixels"]
    return {"role": role, "sha256": expected["sha256"], "pixels": shape["pixels"], "bytes": len(data)}


def price_inputs(rows, expected_ratio, expected_refs):
    actual = [{"model": row["model_id"], "ratio": row["input"].get("aspect_ratio"),
               "resolution": row["input"].get("resolution"),
               "refs": len(row["input"].get("images") or ([row["input"]["image"]] if row["input"].get("image") else []))}
              for row in rows]
    assert actual and all(row["ratio"] == expected_ratio and row["refs"] == expected_refs for row in actual), rows
    return actual


async def reload_and_recover(page, mock_ws):
    pending = await page.wait_for_function("""() => {
      const imageJob=window.__caEditor.getCurrentPageShapes().find(s=>s.type==='generator' && s.meta.job?.uncertain);
      return imageJob ? {id:imageJob.meta.job.id, phasePresent:'phase' in imageJob.meta.job} : false;
    }""", timeout=10000)
    assert await pending.json_value() == {"id": "ws:task2", "phasePresent": False}
    assert not await page.get_by_role("button", name="Show details", exact=True).count()
    await page.screenshot(path=str(OUT / "05-history-pending.png"))
    [project] = parse_qs(urlsplit(page.url).query)["project"]
    project_url = urljoin(page.url, f"/api/comfyart/projects/{project}")
    for _ in range(60):
        response = await page.request.get(project_url)
        assert response.ok
        snapshot = await response.json()
        jobs = [record.get("meta", {}).get("job") or {} for record in snapshot["document"]["store"].values()
                if record.get("type") == "generator"]
        if any(job.get("id") == "ws:task2" and job.get("uncertain") is True for job in jobs):
            break
        await asyncio.sleep(.1)
    else:
        raise AssertionError("the native autosave did not persist the uncertain holder")
    assert len(mock_ws["submits"]) == 2
    await page.reload()
    await page.wait_for_function("""() => window.__caEditor?.getCurrentPageShapes()
        .filter(s=>s.type==='image').length===2""", timeout=20000)
    assert len(mock_ws["submits"]) == 2
    assert not await page.get_by_role("button", name="Show details", exact=True).count()
    return {"holder_persisted_pending": True, "json_phase_omitted": True, "same_task_recovered": True}


async def inspect_recovered_chat(page, chat):
    # Canvas reconciliation and a historical assistant message are separate.
    await page.get_by_role("button", name="历史对话", exact=True).click()
    item = page.locator(".ca-history__item")
    await item.wait_for(timeout=12000)
    assert await item.count() == 1
    await item.click()
    await page.locator(".ca-agent").get_by_text(CASE["brief"], exact=False).first.wait_for(timeout=12000)
    messages = shared.chat_store.list_messages(chat)
    assistant = [message for message in messages if message["role"] == "assistant"]
    pending_copy = page.locator(".ca-agent .ca-chat").get_by_text(PENDING_REPLY, exact=True)
    return {"opened_from_history": True, "assistant_messages": len(assistant),
            "stored_assistant_status": assistant[-1]["status"],
            "prior_pending_copy_visible": await pending_copy.is_visible()}


async def visible_delivery(page, shape_ids):
    await page.locator(".lm-loader").wait_for(state="hidden", timeout=12000)
    await page.evaluate("() => { const editor=window.__caEditor; editor.selectNone(); editor.zoomToFit({animation:{duration:0}}) }")
    await page.wait_for_function("""ids => ids.every(id => {
      const el=document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
      if (!el?.complete || !el.naturalWidth) return false;
      const box=el.getBoundingClientRect(), style=getComputedStyle(el);
      return box.width>40 && box.height>40 && box.left>0 && box.top>0 && box.right<innerWidth && box.bottom<innerHeight
         && style.visibility==='visible' && style.display!=='none' && Number(style.opacity)>0;
    })""", arg=shape_ids, timeout=12000)
    actual = await page.evaluate("""async ids => {
      const images=()=>ids.map(id=>document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`));
      await Promise.all(images().map(img=>img.decode()));
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      return images().map(img=>{
        const box=img.getBoundingClientRect();
        return {decoded:[img.naturalWidth,img.naturalHeight], bounds:[box.x,box.y,box.width,box.height]};
      });
    }""", shape_ids)
    assert not await page.locator(".lm-loader").count()
    assert all(min(img["decoded"]) > 0 and min(img["bounds"][2:]) > 40 for img in actual), actual
    return {"startup_mask_detached": True, "decoded_canvas_assets": actual}


@pytest.mark.parametrize("decision", ["start", "cancel", "missing"])
async def test_photo_split_replay(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch, decision):
    actual_pin = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert actual_pin == [PIN[k] for k in ("head", "tree", "dist")]
    script, _planner, blocked = scripted_llm
    if decision == "missing":
        original_supply = shared.mounted_result

        def reject_poster(model, body):
            if body.get("aspect_ratio") == "3:4":
                return None
            return original_supply(model, body)

        monkeypatch.setattr(shared, "mounted_result", reject_poster)
    terminals = []
    broadcast = shared.bot_turns.broadcast

    def capture(event, payload):
        if event == "turn_done":
            terminals.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, "broadcast", capture)
    shared.write_settings(**{"bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
                             "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2,
                             "agent-budget-loop": True, "memory-enabled": False, "proactive-memory": False,
                             "proactive-skills": False, "proactive-review": False})
    evidence = {"pin": PIN, "case": decision, "fixture_source": CASE["archive_provenance"],
                "brief": script.brief, "external_charges_usd": 0, "approvals": []}
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.environ["PHOTO_SPLIT_CHROMIUM"])
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        browser_posts = []
        browser_errors = []
        history_status = []
        if decision == "recover":
            history_path = re.compile(r"/wavespeed/history/task2(?:\?|$)")

            async def fail_first_history(route):
                assert route.request.method == "GET" and len(mock_ws["submits"]) == 2
                await route.fulfill(status=400, json={"error": {"message": "local test history response"}})

            await context.route(history_path, fail_first_history, times=1)
            page.on("response", lambda r: history_status.append(r.status) if history_path.search(r.url) else None)
        page.on("pageerror", lambda error: browser_errors.append(str(error)))
        page.on("console", lambda message: browser_errors.append(message.text) if message.type == "error" else None)
        page.on("response", lambda r: browser_posts.append((urlsplit(r.url).path.rsplit('/', 1)[-1], r.status))
                if r.request.method == "POST" and re.search(r"/(send|answer|wavespeed/run)$", urlsplit(r.url).path) else None)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            assert not await page.get_by_test_id("skill-run-dialog").count()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            composer = page.locator(".ca-composer__input")
            await composer.fill(script.brief)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            first = await sent.value
            assert first.ok and first.request.post_data_json["text"] == script.brief and not first.request.post_data_json["refs"]
            chat = urlsplit(first.url).path.split("/")[-2]
            evidence["intake"] = await answer_intake(page, mock_ws, decision == "start")

            await shared.wait_card(page, chat)
            assert not mock_ws["submits"] and not mock_ws["uploads"] and not await shared.canvas_images(page)
            evidence["source_price_probes"] = price_inputs(mock_ws["quotes"], "9:16", 0)
            evidence["approvals"].append(await approve_quote(page, chat, "source", "start", decision == "start"))

            await shared.wait_card(page, chat)
            [anchor] = await shared.canvas_images(page)
            assert script.waited["source"]["shapes"] == [anchor["id"]]
            assert script.requests["poster"]["refs"] == [anchor["id"]] and script.requests["poster"]["ref_modes"] == ["content"]
            assert len(mock_ws["submits"]) == 1 and not mock_ws["uploads"]
            evidence["source_before_poster_approval"] = await verify_canvas_bytes(page, anchor, "source")
            evidence["poster_quote_uses_placed_source"] = True
            poster_prices = [row for row in mock_ws["quotes"] if row["input"].get("aspect_ratio") == "3:4"]
            evidence["poster_price_probes_before_approval"] = price_inputs(poster_prices, "3:4", 1)
            if decision == "start":
                await page.screenshot(path=str(OUT / "03-anchor-and-poster-quote.png"))
            evidence["approvals"].append(await approve_quote(
                page, chat, "poster", "cancel" if decision == "cancel" else "start", decision == "start"))
            assert await shared._wait(lambda: terminals, timeout=25)
            [terminal] = terminals
            if decision == "recover":
                assert history_status == [400], history_status
                evidence["recovery"] = await reload_and_recover(page, mock_ws)
                assert history_status[0] == 400 and all(status == 200 for status in history_status[1:]) and len(history_status) > 1
                assert not any("ValidationError" in message for message in browser_errors)
                await page.locator(".lm-loader").wait_for(state="hidden", timeout=12000)
                evidence["recovery"]["chat_after_canvas_recovery"] = await inspect_recovered_chat(page, chat)
            shapes = {shape["id"]: shape for shape in await shared.canvas_images(page)}
            evidence["canvas"] = [await verify_canvas_bytes(page, shapes[anchor["id"]], "source")]
            evidence["self_check"] = terminal["self_check"]
            if decision == "missing":
                check = terminal["self_check"]
                assert (check["expected"], check["generated"], check["placed"], check["missing"]) == (2, 1, 1, 1), check
                assert check["missing_labels"] == [LABELS[1].split(" · ", 1)[0]], check
                assert len(mock_ws["submits"]) == 2 and len(mock_ws["uploads"]) == 1 and len(shapes) == 1
            elif decision != "cancel":
                check = terminal["self_check"]
                assert (check["expected"], check["generated"], check["placed"], check["missing"]) == (2, 2, 2, 0), check
                [(source_model, source), (poster_model, poster)] = mock_ws["submits"]
                assert source["aspect_ratio"] == "9:16" and not source.get("images") and not source.get("image")
                assert poster["aspect_ratio"] == "3:4" and poster["prompt"] == PROMPTS[1]
                [ref] = poster.get("images") or [poster["image"]]
                [upload] = mock_ws["uploads"].values()
                assert mock_ws["uploads"][ref] == upload and upload["sha256"] == CASE["assets"]["source"]["sha256"]
                evidence["poster_source_upload"] = upload
                evidence["submitted_models"] = [source_model, poster_model]
                assert terminal["status"] == "done", terminal
                if decision == "recover":
                    [hero] = [shape_id for shape_id in shapes if shape_id != anchor["id"]]
                    assert 'filename=ws_task2_0.png' in shapes[hero]["src"]
                else:
                    assert not script.delivery_errors, script.delivery_errors
                    [hero] = script.waited["poster"]["shapes"]
                assert len(shapes) == 2 and hero != anchor["id"]
                evidence["canvas"].append(await verify_canvas_bytes(page, shapes[hero], "poster"))
            else:
                check = terminal["self_check"]
                assert check["self_check"] == "skip", check
                assert len(shapes) == 1 and len(mock_ws["submits"]) == 1 and not mock_ws["uploads"]
                assert "poster" not in script.waited
                assert [row["status"] for row in shared.block_list(chat) if row.get("kind") == "plan_quote"] == ["answered", "answered"]
                assert 'quote_declined' in json.dumps([row.get('stop') for row in shared.block_list(chat) if row.get('type') == 'run_stop'])
            assert not blocked and not shared.pending_quote(chat)
            assert [http for path, http in browser_posts if path == "answer"] == [202, 202, 202]
            assert len([path for path, _ in browser_posts if path == "run"]) == len(mock_ws["submits"])
            evidence["rendered_canvas"] = await visible_delivery(page, list(shapes))
            await page.screenshot(path=str(OUT / f"04-{decision}-canvas.png"))
            evidence["passed"] = True
        finally:
            if not evidence.get("passed"):
                await page.screenshot(path=str(OUT / f"diagnostic-{decision}.png"), timeout=5000)
                details = page.get_by_role("button", name="Show details", exact=True)
                if await details.count():
                    await details.click(timeout=2500)
                    evidence["canvas_error_details"] = (await page.locator('body').inner_text()).split("Something went wrong")[-1]
                    await page.screenshot(path=str(OUT / f"diagnostic-details-{decision}.png"), timeout=5000)
            evidence.update(external_provider_requests=len(blocked), native_http=browser_posts,
                            loopback_generation_posts=len(mock_ws["submits"]), loopback_uploads=len(mock_ws["uploads"]),
                            supplier_events=[row["event"] for row in mock_ws["wire"]],
                            loopback_supplier_outputs=mock_ws["outputs"], canvas_delivery_errors=script.delivery_errors,
                            browser_errors=browser_errors, poster_history_http=history_status,
                            tool_sequence=[row["name"] for row in script.issued])
            shared.save(f"{decision}-receipt.json", evidence)
            if chat and chat in shared.bot_turns.ACTIVE_TURNS:
                await page.request.post(urljoin(page.url, f"/api/comfyart/bot/chats/{chat}/stop"))
            await browser.close()
