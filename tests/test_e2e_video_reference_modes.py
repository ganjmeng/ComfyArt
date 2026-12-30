"""Shared canvas input contract, stopping before a job can start."""
import re

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_video_reference_integrity import invalid_modes


async def test_video_inputs_before_generator(app_url, mock_ws):
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(service_workers="block")
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda r: r.abort())
            await page.add_init_script("localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=video-modes&new=1")
            await page.wait_for_function("() => window.__comfyartE2E?.listed().length > 0")
            await page.locator(".lm-loader").wait_for(state="hidden")
            cases = list(invalid_modes())
            i, v, a = [f"/api/view?filename=a.{ext}" for ext in ("png", "mp4", "wav")]
            cases.extend([
                ({"reference_videos": [i]}, "reference_videos"),
                ({"reference_images": [v]}, "reference_images"),
                ({"reference_audios": [v]}, "reference_audios"),
                ({"reference_videos": ["https://example.invalid/a.mp4"]}, "reference_videos"),
            ])
            controls = [
                {"first_frame": i, "last_frame": i}, {"last_frame": i},
                {"first_frame": i, "motion_video": v}, {"first_frame": i, "speech_audio": a},
                {"reference_images": [i] * 9, "reference_videos": [v] * 3, "reference_audios": [a] * 3},
            ]
            results = await page.evaluate("""async cases => {
                const e = window.__caEditor, run = window.__comfyartE2E.command
                const create = e.createShape, update = e.updateShape, rows = []
                let created, meta
                e.createShape = function(s) {
                    if (s.type === 'generator') { created = true; return this }
                    return create.call(this, s)
                }
                e.updateShape = function(s) {
                    if (s.type === 'generator') { meta = s.meta; throw new Error('test boundary') }
                    return update.call(this, s)
                }
                try {
                    for (const args of cases) {
                        created = false; meta = null
                        const r = await run('generate_video', {prompt:'test', ...args})
                        rows.push([created, meta, r.error])
                    }
                    return rows
                } finally { e.createShape = create; e.updateShape = update }
            }""", [args for args, _ in cases] + controls)
            for (created, meta, error), (_, key) in zip(results, cases):
                assert not created and meta is None and key in error
            loop, end, motion, speech, refs = [m for _, m, _ in results[len(cases):]]
            assert loop["lastFrame"] == end["lastFrame"] == i and loop["refs"] == [i]
            assert motion["motion"] == v and speech["speech"] == a
            assert refs["refs"] == [i] * 9 + [v] * 3 + [a] * 3
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
