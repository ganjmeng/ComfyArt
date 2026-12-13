# External ZIP • PULSE-84

Use the head and dist in pins.json. With Node dependencies and Python test requirements installed, run the short loop and asset checks first.

```sh
python -m pytest -q tests/test_skill_read_960.py tests/test_skill_media_1266.py tests/test_e2e_place_image_911.py
```

The full historical repro requires local inputs matching receipt.json in comfyart-zip-dec13/published/replay. Verify SHA256SUMS and follow README.md there. No artwork included here.

1. Import the external ZIP from Skills. Select its installed ID from Composer.
2. Request resources with limit 1, then read tool-plan.json using limit 120 and next_offset until the last page. Compare pagination.json.
3. Read the PNG descriptor and pass skill_image to place_image on the existing 2048 × 1536 baseline. Expect one overlay and zero reuploads.
4. Export at 1×. Reopen in another Chromium process, verify revision and export hash. Hide the overlay and compare baseline bytes. Restore it and compare delivery bytes.

No new provider calls. This verifies static placement only. Sequencer interaction and visual parity remain open.
