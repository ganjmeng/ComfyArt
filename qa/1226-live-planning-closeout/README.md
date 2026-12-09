# External Skill planning closeout

ComfyArt `269aaacac4b2550fa016febd83b1211342f34ea9` rendered two real directions from the frozen external ZIP brief. The native answer card accepted B, **方向乙 · 深色声场**, with HTTP 202. The same assistant message acknowledged the selected design and finished with both stored and live status `done` and `self_check.reason=planning_only`.

The two MCP calls were `skill` and `ask_user`. The project canvas retained zero shapes. Quotes, uploads, media tasks, blocked attempts, and image input to the model were all zero.

WaveSpeed returned three successful text-model responses. This run cost **US$0.004755588**. The earlier run cost **US$0.008682288** and stopped when the original test fixture blocked a legitimate isolated memory call. That outcome is preserved separately. The total for both runs was **US$0.013437876**.

The sidebar image is a Chromium capture of the actual conversation after B was accepted. The direction-card JPEG captures the choice before submission. [Sidebar](planning-sidebar.png) · [Direction card](planning-card.jpg) · [Pinned source and provider receipt](receipt.json) · [JUnit](browser.xml)

The replay reuses the external ZIP fixture and local ComfyArt harness. To repeat against the exact checkout, restore the tracked `dist` and `src/skills.ts` files when using a sparse checkout. Set `SONA_EXPECTED_HEAD` to the pin above and `SONA_TEST_FIXTURE` to the path containing the shared `loopback_fixture.py`. Run `./run.sh` with the checkout, an unused output path, and the private WaveSpeed binding file. The runner restricts model requests to text and passes memory only for the isolated active chat. The temporary project and settings are discarded when it exits.
