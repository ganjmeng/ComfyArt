# #1245 Imported ZIP Skill option review

Real Chromium imported a temporary external `SKILL.md` ZIP through Skills → Import, found it under Personal, and selected it in the Composer. The application sent the stable Skill ID `yebai-option-review-qa`. The scripted test agent checked the same ID in the turn text, used shared MCP `skill` to read the actual imported instructions and bundled `review.json`, then passed that recipe into the shared `ask_user` tool. [Draft #1245](https://github.com/ganjmeng/ComfyArt/pull/1245)

The card started with no option selected. Its three thumbnails decoded from the paid ComfyArt YEBAI archives, and their full PNG digests matched in A/B/C order both before selection and after reopening. The QA operator selected B and entered all three reasons through the native card. The app accepted the answer with HTTP 202. Closing the page and reopening its history restored the same Skill ID, question, selected B, and A/C pass reasons. The next scripted turn received the reasons as historical context with no new action or approval. [Native receipt](receipt.json) · [Chromium result](browser.xml) · [Three original board receipts](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1100-yebai-grounded-b0d10906/reference/direction-originals.json)

![Actual Chromium chat after reopen, with the imported Skill and the saved decisions](external-skill-reopened-review.jpg)

The screenshot is cropped to the complete left chat column of the native app after reopen. The image bytes are archived paid assets and the real project UI owns import, selection, validation, and reopen. The test agent is scripted and the minimal host filesystem endpoint serves as a local facade to actual ZIP upload and read paths. The historical directions remained unselected on both sides. B and its reasons belong to this local test. The offline fixture recorded zero supplier quote, upload, or job and no new cost.

## Replay

Use a clean checkout at `68dcaa350db47e59eaa93ad5ff01d94ff0b55e82`, tree `869f6fd9ac888d94746c419faecd33bdef27d466`, dist `b48fd23af86da438965dcbbb5a9356725394b567`. The supplied launcher clears inherited credentials, allows only loopback, and requires three SHA-verified archived `board-0N.png` files. It uses hard links where permitted and read-only archive symlinks on the local overlay. The test host, selected project, and temporary Skill are discarded after the run. The fixture uses the shipped `tests/test_skill_option_reasons_e2e_911.py` browser flow with a ZIP entry and actual Skill reads.

```bash
REVIEW_BOARD_DIR=/workspace/scratch/comfyart-911-frozen-evidence/qa/1100-yebai-grounded-b0d10906/live \
  bash fixture/run.sh /tmp/yebai-external-review-new /path/to/ComfyArt
sha256sum -c SHA256SUMS
```
