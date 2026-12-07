# Repeat the loopback-only CRT replay

This entry point runs the exact native Chromium replay on a clean, pinned ComfyArt checkout. It reuses the original #1136 fixture archive and the existing one-still loopback guard by path. Linux, system Chromium, a C compiler, and the project's existing Python test environment are required.

- The CRT archive must contain `CASE.json`, `PAID_REPLAY.json`, `single_still.py`, and access to the paid receipt and PNG at the relative paths in `PAID_REPLAY.json`.
- The shared fixture must contain the previously used `loopback.c`, `replay.py`, and its helper modules from the #45 replay.
- The process clears its inherited environment, uses only the local planner and supplier fixture, and writes to a fresh directory outside the product checkout.

```bash
CRT_ARCHIVE=/path/to/qa/1136-crt-paid-e2bfeb6/fixture \
CRT_SHARED_FIXTURE=/path/to/qa/1136-crt-paid-e2bfeb6/fixture/shared \
CRT_LOVART_ORIGINAL=/path/to/frozen-lovart-png \
CRT_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /path/to/combined/ComfyArt /tmp/crt-shared-fit-replay
```

`CRT_EXTRA_PYTHONPATH` optionally locates existing Python test packages. `CRT_TMP_ROOT` can point to a writable temporary filesystem. The resulting `flare/canvas-delivered.png` is the browser-downloaded PNG. Its raw companion stays in the historical archive. The expected original and fitted SHA-256 values are in `EVIDENCE.json`.

If the local exact commit object is unavailable, use a fresh dedicated worktree at `e2bfeb6cca4a7ea6fe93e4038469bec97b49b38e`. Apply the adjacent patch to its index, verify the resulting tree, and import the pinned local commit record. Run these steps from the dedicated worktree.

```bash
gzip -dc /path/to/evidence/SHARED-FITTER.patch.gz | git apply --index
test "$(git write-tree)" = bd6a2c3f11a4f08426b11fb069095f9ee0685a7e
candidate=$(git hash-object -t commit -w /path/to/evidence/LOCAL-COMMIT.txt)
test "$candidate" = 43ec71bc44780a9f61b0261a7534e7f1f1f39dfa
git checkout --detach "$candidate"
```
