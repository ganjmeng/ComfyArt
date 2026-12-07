# Local combined native repro

Use this archived fixture with a clean checkout of `pins.json`. The test fixture and checkout should be sibling directories, named `fixture` and `ComfyArt`. Linux test prerequisites are Chromium at `/usr/bin/chromium`, a C compiler, Git, Python project/test dependencies and browser loopback TCP. The runner clears service credentials and removes its temporary home and shim after the run.

The exact local product combination was made from `bc05342a` with second parent `5c85bbb9`. Resolve only the generated `dist` conflicts by rebuilding with the repository's locked dependencies, Node 24.22.3, and no nested `node_modules/node_modules` link. The resulting exact source and distribution trees are pinned in `pins.json`.

```sh
CLOTHING_REVIEW_ASSETS=/path/to/review-archive \
CLOTHING_REFERENCES=/path/to/round-four-archive/911/lovart-ai/clothing-swap \
CLOTHING_HISTORICAL=/path/to/review-archive/911/ours/clothing-swap/main-88cbd358 \
CLOTHING_QA_PYTHON=/path/to/venv/bin/python \
./run.sh /tmp/clothing-reference-integration-replay
```

The test is adapted from the frozen #39 fixture. It preserves the same question, answer, prompt, historical stand-in artwork and supplier assertions. The added assertions check the project drawer, selection bounds, empty draft canvas, order of ordinary loose input references and exactly one placed image. All dependencies and media are read in place.
