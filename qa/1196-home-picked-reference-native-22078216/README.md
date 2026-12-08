# #1196 Home picked-Agent references

Desktop Chromium passed on commit `22078216d1b358fa172a6f1ca838ce940eb1a7e8`, tree `9071240c584bcf14124314145bf34e43d5fb976c`, dist `17a5f5b13544c17cf9b08c76a01599a3448fdc1b`. This supplements the marketplace modal test with the separate Home composer entry.

The test uses Home → **+** → **Skills** → **Yingzao** in Agent mode, uploads two local PNGs and enters the new project. Each file uploads once. The drawer and composer show the two images in the same order. A user-authored reference note survives project reopening and appears in the single explicitly sent request. Both sent originals have the same SHA-256 as the uploaded inputs.

A new project then opens the same two input URLs through the existing `?skill=&ref=` link format. Both stay in the composer through two refreshes. The open project reference drawer has zero entries and the canvas is empty. The old link causes zero further uploads or sends. Both paths together cause zero supplier quotes or submissions.

| Home picked-Agent after reopening | Old incoming link after two refreshes |
| --- | --- |
| ![Two numbered references and a saved note in the project drawer](home-picked-project-references.png) | ![Two composer attachments and an empty reference drawer](legacy-project-after-two-refreshes.png) |

[Structured receipt](home-picked-reference-receipt.json) · [Chromium JUnit](chromium.xml) · [#1196](https://github.com/ganjmeng/ComfyArt/pull/1196)

## Replay

Copy the test into `tests/` in an isolated checkout of the commit above. With project Python test dependencies and `/usr/bin/chromium` available, run from this evidence directory. Set `BOARD_QA_PYTHON` and `BOARD_TEST_PYTHONPATH` for the local test environment if needed. The script uses loopback only and writes to a fresh evidence directory.

```bash
cp fixture/test_e2e_home_picked_reference_handoff.py /path/to/ComfyArt/tests/
BOARD_LOOPBACK_C="$PWD/fixture/loopback.c" \
  bash fixture/reference-run.sh /path/to/ComfyArt /tmp/1196-home-native \
  tests/test_e2e_home_picked_reference_handoff.py
```
