# #14 style-reference tracking replay

ComfyArt `5c85bbb9d6dd6eb23ae21efac69ed712351bf614`, tree `3016f2642f99938105c87a32abcdc87c07ad58eb`, uses the same built `dist` (`b6054dd78485c72025f73d800a164dc00e3fa741`) as the earlier [visual evidence](../style-transfer-reference-bca5e579/). The screenshots on that page were captured on `bca5e579`. This directory records a separate exact-head Chromium replay and adds no duplicate screenshots to the archive.

Use the [portable prerequisites](../style-transfer-reference-bca5e579-portable/README.md), then run this directory’s `run.sh`. It uses the frozen test and verified original images from the earlier archive, with the exact product pin listed here.

```sh
REVIEW_ASSETS=/path/to/comfyart-review-assets \
COMFYART=/path/to/pinned-comfyart-checkout \
COMFYART_QA_PYTHON=/path/to/test-venv/bin/python \
./run.sh /tmp/style-transfer-5c85bbb9-result
```

The test uses a scripted planner and a local price and supplier fixture. It checks one style-only original upload, one visible 11-credit confirmation with the under-limit approval copy, one native Start, one submit and the decoded historical 1664×2224 PNG. Original source and placed output SHA-256 appear in `receipt.json`. There is no external service traffic or spend in the replay.

The exact run passed in 7.75 seconds. All receipt fields besides the product pin match the published visual run. See [machine receipt](receipt.json) and [JUnit](browser.xml).
