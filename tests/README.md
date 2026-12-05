# WaveSpeed mock evidence

The shared HTTP fixture in `test_e2e_comment_edit.py` records the model and JSON body for each actual submit request. The task responses expose that request as `requested`, and the CDN serves each task its own output. Keep explicit expectations for the provider body in tests, independent of the mock's geometry calculations. In quote flows, check the price request and submit request separately before checking the dimensions of the downloaded file.

An exact pixel pair on the wire determines the mock PNG dimensions. For aspect-ratio-only requests, the fixture uses the requested ratio and a synthetic resolution-tier mapping. That mapping verifies the application's geometry pipeline. Real provider dimensions, delivery fidelity, and visual quality require provider evidence. The echo uses null pixel values when the provider POST only specifies a ratio and tier. An explicitly overridden `RESULT` can simulate a provider mismatch while the echo continues to describe the request. Requests without geometry still get a placeholder image for delivery tests, and these tests should leave geometry expectations to a fixture that controls it.

`test_mock_wavespeed_payload_990.py` checks distinct text-to-image and reference-image submissions, independent task downloads, and a case where a fixed 960×960 response must fail the provider assertion after a 512×512 POST. The same assertion checks exact dimensions when the POST contains them and requires an explicit tier for ratio-only image requests. The test uses local HTTP and the real adapter. The manual `mock_wavespeed_server.py` uses the shared request decoder and task-specific CDN outputs too.

## Audit boundaries

| Entry point | What it observes | What its fixture supplies |
| --- | --- | --- |
| `test_e2e_fullapp_982.py`, `test_skill_e2e_994_user_ratio.py` | The real application's provider POST and the normalized MCP call. The #994 rollback cases exercise a different POST. A single POST does not prove how many outputs a provider delivers. | The shared server renders PNG dimensions from the submitted geometry. |
| `test_e2e_skill_canvas_707.py`, `test_e2e_skill_sunburst_size_911.py` | POST model and geometry, and how the canvas handles files selected to match or differ from that request. | Controlled PNGs for placement and size notices. Their pixels answer only what the application did with the supplied file. |
| `test_e2e_953_studio_quote.py` | Studio model selection and the provider POST. Agent cases require a visible quote line and chat history model pill. The English generic Auto case hides each element in turn to verify the assertions catch it. | Task-specific PNGs and request echoes from the shared geometry helpers. The scripted Agent quote prices remain fixture values. |
| `test_skill_e2e_portrait_studio_redo.py` | The actual submitted model, prompt, and task count. | Fixed-size labeled result images for redo placement. |
| `test_wavespeed.py` and its consumers | Captured HTTP request bodies or deterministic request behaviors exercised in each test. | Catalog, prices, failure states, and result bytes chosen for the particular adapter test. |
| `agent_regression/harness.py` | Scripted loop behavior, submit routes and call counts. | The fake page constructs jobs. That entry point cannot verify which payload the production page would submit. |

For other test paths, inspect the fixture's submit handler and follow the asserted value back to `request.json()` or a transport capture. Geometry assertions that only read a rendered image, compare normalized MCP arguments, or default a missing provider field are insufficient for a provider-body claim. Check a deliberately different POST against the same assertion. The HTML, JavaScript, and in-process fakes require that same provenance check when they are used to make provider-body claims.

The Logo Material Explorer browser case in `test_e2e_fullapp_982.py` chooses a material on the real question card and approves the real quote before the mock receives any image submission. It matches the uploaded logo bytes and the approved price input to the actual provider request. A second case changes only the submit geometry to 1024×1024 and verifies that the same 2048×2048 provider assertion rejects it while the quote and normalized tool arguments still describe 2048×2048.

The Character Sheet Design case uses the same browser question and quote flow with a portrait reference. The test selects a wide expression and pose sheet on the question card and verifies one 16:9, 2k provider request and a 2048×1152 image on the canvas. The browser case uses the current plaza entry. `test_skill_output_982.py` still verifies the legacy named presets independently.

The Mobile App Visual Design case adds a free review of the planned screens and five states before the quote. It checks that neither question reaches the provider, then approves one default widescreen direction board and verifies the corresponding POST and 2048×1152 canvas image. The final direction card waits for a choice without submitting another image. `test_mobile_app_visual_design_1066.py` separately covers the explicit 9:21 override.

The Studio fixture's self-check posts two different image geometries and downloads them in reverse order. The previous fixed CDN image gave a 1024×1024 file even for a 3:4, 2k request. The check verifies both downloaded sizes independently of the dimensions echoed in JSON.

The storyboard flow in `test_storyboard_flow.py` uses clips whose first and last frames have different colors. It checks the actual provider POST's reference URL against the bytes received by the upload endpoint. Reusing the first clip's last frame in the third scene still produces the fixture's joined video, but the same request assertion catches the wrong reference.

The four-image product packaging browser test compares the quoted model with the model received on the mock server's submit route, matched by prompt. The alternate-route case changes one HTTP path and keeps the payload and mock images the same. Its quote-to-submit assertion detects the changed model even though the four results still reach the canvas.

The clothing swap browser tests match each URL in the provider POST to the bytes of the original person or garment file. Reversing only the outgoing references keeps the composer order, model, output geometry and single canvas result intact. The provider reference assertion detects the swapped roles.

The WaveSpeed 3D test matches the four multiview POST references to distinct front, left, back and right fixture files by uploaded bytes. A second case reuses the front URL in the back slot while preserving all uploads, the route, the four-element request and task completion. The same assertion detects the missing back view.

The shared adapter fixture in `test_wavespeed.py` captures every model POST before choosing a response status. It keeps successful mock responses in a separate list for task polling. The confirmation test expects zero model POSTs and zero media uploads when the app returns 409 before submission. The provider-error tests expect exactly one actual POST even when the provider returns an error. An HTTP error response gives no independent evidence of whether the provider billed an attempt.

The Pose Fission browser test checks the uploaded bytes referenced by each of the four provider POSTs against the selected portrait. Substituting one valid image in the third request preserves the prompt, dimensions and all four canvas placements, while the portrait assertion identifies the affected shot.

The Whisper route tests follow the actual model POST's audio URL to the multipart upload bytes of a synthetic recording. They check one model POST whether the caller supplies a duration or the quote uses the 60-second fallback. An equal-length synthetic recording produces the same fixture transcript and price request, while the upload assertion distinguishes the source.
