# SONA browser QA for the shared image-source gate

Fixtures stay outside the source checkout. Use the existing SONA brief and fixed B / C / A answers in `frozen-brief.json`. The reference file must equal the original Lovart PNG (2048×1536, archive commit `c16b4c56898fff161ef2c2657dd96c46656fdac5`, blob `1fcc485edb5db9bd979d5faca413dbf0e4ae0bd8`, SHA-256 `5f4cc67609850ade30df2bea24ef57e2178cbcc23e9fbe2f69ca80f22ac850e2`). Use original bytes, including the PNG ancillary metadata.

| Mode | Assertions |
| --- | --- |
| `anchored` | Explicit stage 1 one-row Start and actual 4:3 canvas placement, then explicit stage 2 three-row Start. One text-to-image POST and three 16:9 edit POSTs. Every edit traces its source upload to the archived PNG bytes. |
| `uploaded` | Standard product image upload through the actual composer. No producer quote or POST. Stage 2 has one three-row Start, three edits and matching source bytes. |
| `early-missing-ref` | Stage 2 section quote without any source returns a tool refusal before pricing. Zero cost cards, Start, image-provider prices, uploads and POSTs. |
| `wrong-upload-ref` | Actual reference attachment is `loose:0` from a genuine composer-only handoff. A separately uploaded but unselected image exists at the decoy `/api/view` URL. A quote that proposes the decoy receives a tool refusal before any provider price, Start or POST. |
| `wrong-anchor-mode` | The Stage 1 anchor is accepted and actually placed. Stage 2 cites the exact placed shape with `style` instead of `content`. The fixture records provider state at that model boundary and verifies no additional price, Start, POST or upload. |
| `uploaded-continue` | A genuine initial user Send attaches `loose:0` via the normal skill-link composer. A two-step budget fixture pauses after intake, before supplier traffic. A real Continue on the original owned run supplies no new brief or refs. The original stored user message is still present once and the resulting three edits match its source bytes. |
| `anchor-only-explicit` | A real Send requests `为声屿 SONA Mini 2 设计一张官网首屏图`. Approve only the stage-one quote, then return a completion claim twice with no stage-two quote. Verify the original PNG remains on the canvas, the UI reports one missing final image and no additional supplier request occurs. |
| `anchor-only-implicit` | The same user-facing transition with only `设计官网首屏` in the composer. The source must land and remain visible, and the unfinished deliverable must keep the turn from resolving as done. |

From the exact source checkout, write `SONA_PINS` as a JSON object with the full `head`, `tree`, and `dist` Git IDs. Use a distinct `SONA_OUT` for each replay. Set `SONA_REFERENCE_PNG` to the original Lovart PNG and `SONA_LOOPBACK_PRELOAD` to the localhost-only test preload, plus `SONA_PYTEST` or `SONA_TEST_PYTHONPATH` if the installed pytest and Playwright live in different prefixes. Run `bash /path/to/fixture/run.sh anchored` or the desired case. The runner refuses a dirty checkout or reused output and removes its temporary test link.

`loopback_fixture.py` adapts the previously archived #1109 replay and imports existing repository Chromium, prompt and ComfyUI stubs. Approval requests and production MCP/provider request routing are exercised in the browser and its local HTTP server. The test model and paid-provider APIs are loopback substitutes. Browser outbound traffic is blocked. This fixture checks source authority, protocol and accounting boundaries using mock outputs.
