# Project references + recovered results integration browser replay

Run two independent native Chromium cases sequentially against one pinned, clean ComfyArt checkout. The first uses the archived desktop #41 reference scenario, including the local price query before Start, same original reference bytes, final artifact bytes, and a restored reference. The second uses the archived #46 recovery and #1194 observer workflows. It covers task history 400→200, a completed message's historical receipt, concurrent duplicate saves, and a second open tab updating without navigation. The output keeps one unannotated viewport crop per case.

The reference and recovery cases run in fresh homes, reuse existing frozen images and fixtures by path, and use only the existing loopback planner and supplier. No source build or provider credentials are needed. Requirements are Linux, system Chromium, a C compiler, and the existing ComfyArt test Python environment.

```bash
STACK_QA_REVIEW_ROOT=/path/to/review-assets \
STACK_QA_PHOTO_SPLIT_ARCHIVE=/path/to/review-assets/911/lovart-ai/photo-split-poster \
STACK_QA_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /path/to/integrated/ComfyArt PIN.json /tmp/comfyart-combined-native
```

The photo-split archive must contain `notes.txt`, `turn2-notes.txt`, and the two PNGs under `originals/`. `STACK_QA_PYTHONPATH` adds extra Python dependencies. `STACK_QA_TMP_ROOT` optionally points to a writable temp filesystem. The output directory must be new and outside the product checkout. Both cases write their own JSON receipts, browser log and JUnit XML.
