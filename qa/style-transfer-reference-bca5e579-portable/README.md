# Portable #14 style-reference replay

This runner uses the published native Chromium test in `qa/style-transfer-reference-bca5e579`. Its inputs come from the `e9acd131` review archive. The runner checks twelve archive file hashes, so a Git checkout and an extracted archive are both supported. It separately requires a clean ComfyArt checkout at `bca5e57918c28fb711b1069fa1884f64fb7d0d5a`, tree `be27816056443368daf7408a6a9d76ea1bc92762`, built `dist` `b6054dd78485c72025f73d800a164dc00e3fa741`.

On Linux, provide `/usr/bin/chromium`, a C compiler, Git, `sha256sum`, loopback TCP, and a Python environment with ComfyArt’s runtime and test dependencies plus Playwright. The test uses the committed build. `COMFYART_QA_PYTHON` defaults to `python3` and `COMFYART_QA_PYTHONPATH` can add already installed dependencies. The output directory must be new, have an existing parent and sit outside both input trees.

```sh
REVIEW_ASSETS=/path/to/comfyart-review-assets \
COMFYART=/path/to/pinned-comfyart-checkout \
COMFYART_QA_PYTHON=/path/to/test-venv/bin/python \
./run.sh /tmp/style-transfer-bca5e579-result
```

`REVIEW_ASSETS` defaults to the archive containing this directory when published under `qa/style-transfer-reference-bca5e579-portable`. `COMFYART` defaults to the current directory. `COMFYART_QA_TMP_ROOT` defaults to `/tmp`. Use a temporary filesystem with enough space for the Chromium profile and both original PNGs. The runner removes its temporary home, package alias, pytest files and network shim when it exits. Screenshots, the receipt, browser log and JUnit report remain in the requested output directory.

The archived #41 reference-panel helper and archived #1132 baseline provide the browser setup and shelf selectors. The test runs the real composer, Local agent, MCP, approval, supplier adapter and canvas with a scripted planner and loopback supplier. A local price response fixtures US$0.1035, yielding the 11-credit native approval card. Only one `loose:0` style reference and one output are allowed. The browser confirms once, then the test records a single original upload and one mock submit. No external service credentials are read, and the test incurs no charges.

The portable run passed once in 7.93 seconds with the archived test unchanged. Its `receipt.json` is byte-for-byte identical to the published receipt (`e708f323c66c8ac2cb6a9f80cb40cd870fcad7d8b4f015d163921c51f10bd6c1`). It verified the original input (`15d1991f6f50010f56fc76063b02fe774a847781b5271ceeaf220e6d7e2546e1`) and the decoded 1664×2224 historical output (`2d8d52b57cf93173e1ccc9a86b48309a69ed5c7698d47312491e96e05ee24dc7`).
