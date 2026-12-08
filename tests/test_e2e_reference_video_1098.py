"""Exercise the built canvas command's native reference video graph."""

import json

import pytest

pw = pytest.importorskip("playwright.async_api")
from test_e2e_skill_canvas_707 import _boot, app_url, mock_ws  # noqa: E402,F401

NATIVE_MODEL = "alibaba/wan-3.0/reference-to-video"
CLIP = "shape:native-video-ref"
IMAGE = "shape:native-image-ref"
MAKE_REFS = """() => {
  const editor = window.__caEditor
  const make = (id, type, name, y) => {
    const assetId = `asset:${type}-reference`
    editor.createAssets([{ id: assetId, typeName: 'asset', type, meta: {},
      props: { name, src: `/api/view?filename=${name}&type=input`, w: 640, h: 360,
        mimeType: type === 'video' ? 'video/mp4' : 'image/png', isAnimated: type === 'video' } }])
    editor.createShape({ id, type, x: 40, y, props: { assetId, w: 640, h: 360 } })
  }
  make('shape:native-video-ref', 'video', 'sealed-clip', 80)
  make('shape:native-image-ref', 'image', 'reference.png', 480)
}"""


@pytest.mark.parametrize("case", ["muted", "audio-omitted", "bound-loose", "wrong-kind", "loose-unbound"])
async def test_native_reference_video_command_preserves_approved_graph(app_url, mock_ws, case):
    audio = None if case == "audio-omitted" else False
    clip = IMAGE if case == "wrong-kind" else "loose:1" if case in ("bound-loose", "loose-unbound") else CLIP
    approval = {
        "model": NATIVE_MODEL,
        "ratio": "16:9",
        "duration": 7,
        "resolution": "720p",
        "generate_audio": audio,
        "references": {"reference_videos": [clip], "reference_images": [], "reference_audios": []},
        "sources": {"reference_videos": ["/api/view?filename=sealed-clip&type=input"
                                         if case == "bound-loose" else None],
                    "reference_images": [], "reference_audios": []},
        "seal": "offline-reference-fixture",
    }
    browser_requests = []
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page()
            await _boot(page, app_url)
            await page.evaluate(MAKE_REFS)

            async def mock_submit(route):
                browser_requests.append(route.request.post_data_json["inputs"])
                await route.fulfill(status=200, json={"prompt_id": "ws:fixture-video"})

            await page.route("**/comfyart/wavespeed/run", mock_submit)
            result = await page.evaluate(
                "args => window.__comfyartE2E.command('generate_video', args)",
                {"prompt": "Animate the approved reference clip", "model": NATIVE_MODEL, "auto_model": True,
                 "ratio": "1:1", "duration": 5, "resolution": "480p", "reference_videos": [clip],
                 "_reference_video": approval},
            )
            print(json.dumps({"case": case, "result": result, "browser_requests": browser_requests}))
            if case in ("wrong-kind", "loose-unbound"):
                assert not result["ok"]
                assert browser_requests == []
                return
            assert result["ok"] and result["result"]["model"] == NATIVE_MODEL, result
            [inputs] = browser_requests
            [holder] = result["result"]["ids"]
            assert holder.startswith("shape:") and inputs["_reference_video_holder"] == holder
            assert result["result"]["task_id"] == "fixture-video"
            assert inputs["feature"] == "reference_to_video"
            assert (inputs["model"], inputs["ratio"], inputs["duration"], inputs["resolution"]) == (
                NATIVE_MODEL, "16:9", 7, "720p",
            )
            # The typed video asset has a suffixless source. File extension inference must not turn it into a still.
            assert inputs["reference_videos"] == ["sealed-clip [input]"]
            assert inputs["reference_images"] == inputs["reference_audios"] == []
            assert inputs["_reference_video"] == approval
            assert "custom" not in inputs and "auto_model" not in inputs
            if audio is None:
                assert "generate_audio" not in inputs.get("params", {})
            else:
                assert inputs["params"]["generate_audio"] is False
            assert len(mock_ws["submits"]) == 0
        finally:
            await browser.close()
