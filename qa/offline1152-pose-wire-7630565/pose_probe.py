"""Run real Chromium in the gate's offline test configuration."""
import sys
from urllib.parse import urlsplit

sys.path.insert(0, "tests")
sys.path.append("/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages")
from playwright.async_api import Browser, BrowserType

original_launch = BrowserType.launch
original_new_context = Browser.new_context


async def launch(browser_type, **kwargs):
    return await original_launch(browser_type, executable_path="/usr/bin/chromium", **kwargs)


async def local_only(route):
    url = urlsplit(route.request.url)
    if url.scheme not in {"http", "https"} or url.hostname in {"localhost", "127.0.0.1", "::1"}:
        await route.continue_()
    else:
        await route.abort()


async def new_context(browser, **kwargs):
    context = await original_new_context(browser, **kwargs)
    await context.route("**/*", local_only)
    return context


BrowserType.launch = launch
Browser.new_context = new_context
import pytest

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess

from PIL import Image

OUTPUT = Path(__file__).parent
OVERWRITE = "--substitute" in sys.argv
PHASE = "baseline" if "--baseline" in sys.argv else "candidate"


class PoseWireProbe:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        from ComfyArt.api import wavespeed
        from ComfyArt.bot import shot_plan

        mock = item.funcargs["mock_ws"]
        patch = item.funcargs["monkeypatch"]
        expected = item.module.PERSON.read_bytes()
        with Image.open(BytesIO(expected)) as source:
            replacement = BytesIO()
            Image.new("RGB", source.size, "#8c4280").save(replacement, format="PNG")
        alternate = replacement.getvalue()
        third_prompt = shot_plan.build_shots(4, 0, shot_plan.SCENE_DEFAULT)[2].prompt_en
        original_payload = wavespeed.build_payload

        async def substitute(session, schema, inputs, model):
            body = await original_payload(session, schema, inputs, model)
            if model == item.module.NANO_PRO_EDIT and body.get("prompt") == third_prompt:
                assert len(body["images"]) == 1
                body["images"] = [await wavespeed._upload(session, "", alternate, "audit-distinct.png")]
            return body

        if OVERWRITE:
            patch.setattr(wavespeed, "build_payload", substitute)

        async def screenshot(page, _sid, name, lang):
            if name == "ask-card-plan" and not OVERWRITE:
                card = page.locator('[data-testid="question-dock"] .ca-q')
                await card.screenshot(path=str(OUTPUT / f"{PHASE}-{lang}-question.png"))

        patch.setattr(item.module, "_shot", screenshot)
        result = yield
        failed = result.excinfo is not None
        if failed and not (PHASE == "candidate" and OVERWRITE):
            return
        if failed:
            assert "Pose Fission shot 3 POST did not use the selected portrait" in str(result.excinfo[1])
        assert len(mock["submits"]) == 4
        _, agent = item.funcargs["local_agent"]
        rows = agent["wait"]["results"]
        assert len(rows) == 4 and all(row.get("placed") for row in rows)
        hashes = [
            sha256(mock["uploads"][body["images"][0]]["data"]).hexdigest()
            for _, body in mock["submits"]
        ]
        expected_hash = sha256(expected).hexdigest()
        alternate_hash = sha256(alternate).hexdigest()
        assert hashes == [expected_hash, expected_hash, alternate_hash if OVERWRITE else expected_hash, expected_hash]
        label = f"{PHASE}-{'wrong-third' if OVERWRITE else 'selected-portrait'}-{item.funcargs['lang']}"
        (OUTPUT / f"{label}.json").write_text(json.dumps({
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "case": label,
            "test_outcome": "failed at source bytes" if failed else "passed",
            "expected_source_sha256": expected_hash,
            "synthetic_alternate_sha256": alternate_hash if OVERWRITE else None,
            "actual_provider_post_rows": [
                {"path": f"/api/v3/{model}", "request": body, "source_sha256": digest}
                for (model, body), digest in zip(mock["submits"], hashes, strict=True)
            ],
            "canvas_placements": rows,
        }, ensure_ascii=False, indent=2) + "\n")
        print(label, "source_matches", [digest == expected_hash for digest in hashes], "placed", len(rows))


test = "tests/test_a_class_fullapp_e2e_911.py::test_fullapp_pose_fission_plan_confirmed_four_bound_nano_pro_submits"
nodes = [test + "[zh]"] if OVERWRITE else [test]
raise SystemExit(pytest.main(["-q", "-s", *nodes], plugins=[PoseWireProbe()]))
