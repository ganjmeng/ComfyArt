# Merge gate (`scripts/gate.sh`)

`scripts/gate.sh <slug>` is the source of truth for PR gating; manual pytest runs don't count.
Worktree = `$GATE_ROOT/wt_<slug without '-'>` (default root `/workspace`).

Stages: `tsc` → UNIT (`-k "not e2e"`, the whole unit suite since #712) → `vite build` (local only) → pre-checks → E2E (`-k "(skill and e2e) or 650 or creator or (e2e and 712)"`).

## Excluded tests (`gate_skip`)
Every stage runs with `-m "not gate_skip"`. A test that fails on clean main for a reason outside the PR is marked
`@pytest.mark.gate_skip(reason="... (#issue)")` (marker registered in `pyproject.toml`); never deselect it by name.
The reason must name the issue tracking the fix; remove the marker in that fix. `pytest -m gate_skip` lists them.

## Pre-checks / hardening
- Worktree basename containing `-` is rejected (hyphens break imports); name it like `wt_gatepre`.
- Fails if `node_modules` already exists in the worktree before `cp -al` (and leaves it untouched).
- Before the UNIT stage and again before E2E: fails fast if another `python -m pytest` is running, or a port in `GATE_PORTS` (default `9392`, mock WaveSpeed) is busy.
- Per stage: prints `collected=N collect_exit=0` from the same pytest process that runs the tests (or `collected=COLLECTION_ERROR` and does not treat a broken collection as a pass). A separate `pytest --co` is no longer run before every stage. The node-missing preflight still uses `--co`, because those tests are not executed. Then the stage prints the pytest `exit=` code and fails on non-zero, and fails if the log has `error`/`ERROR` lines.
- On any failure: logs (tsc, collect, pytest tracebacks, build) are archived to `/tmp/gate_<slug>_XXXX.failure.tar.gz` and the path is printed.
- Ownership: after pre-checks pass the gate writes `.gate_owned` (its PID) in the worktree; cleanup/trap only touch the worktree (dist reset, node_modules removal) if that marker is present and ours, then remove it. A pre-existing marker makes the gate refuse (exit 2).
- Last line is always `<slug> GATE_EXIT=<code>`.

Env overrides: `GATE_ROOT`, `GATE_MAIN` (node_modules source), `GATE_PY`, `GATE_WT`, `GATE_PORTS`,
`GATE_UNIT_WORKERS` (default 4, `0` = serial), `GATE_E2E_WORKERS` (default 2, hard cap 2, `0` = serial).
Helpers live in `scripts/gate_lib.sh`; tests in `tests/test_skill_gate_precheck.py`.

## Parallel pytest (`pytest-xdist`)
`scripts/gate.sh` imports `xdist` with `GATE_PY`. If that import fails, or a worker count is `0`, the stage is one serial pytest process (same tests, same `-k` / `-m`).

When xdist is available:
- UNIT pure tests (no Playwright, no fixed port) run with `-n $GATE_UNIT_WORKERS --dist loadfile` (default 4).
- Playwright files that UNIT would otherwise select (`not e2e`, for example `tests/test_user_bubble_chips_940.py`) run with `-n $GATE_E2E_WORKERS` (default 2, never more). That keeps headless Chromium off the wide pool on a 15 GiB / 0-swap host.
- E2E uses the same capped pool.
- `--dist loadfile` pins each file to one worker, so a module-scoped server or screenshot directory is not split across processes.

Fixed listeners are a serial bucket (`-n` omitted), ahead of either pool:
- `tests/mock_wavespeed_server.py` binds **9392** (mock WaveSpeed) and **8392** (app). It is not a pytest module (`python_files = test_*.py`); no collected test binds 9392. Any `test_*.py` that mentions those ports as whole numbers (or `GATE_PORTS`) still runs serially so two workers cannot grab the port. `tests/test_skill_gate_precheck.py` is in that bucket only because it embeds the port literals; it still runs once.
- `tests/test_ui_controls_batch.py` serves Vite on **5210** (`tests/js/confirm-fixture.vite.ts`, `strictPort`).
- `tests/test_svg826_canvas_tip.py` serves Vite on **8766**.
- **5174** (`tests/js/provider-admin/vite.config.ts`) is included in the same list; no current test binds it.
- `tests/test_e2e_auto_chain_707.py` drives the live page through `submit_command`'s 20s budget. It passes alone and times out when a second Chromium is running, so it stays in the serial bucket.

Shared output paths checked for cross-file collisions: `docs/qa/707-local-canvas/` (`test_e2e_skill_canvas_707.py` only), `.tmp-svg826-public/` (the 8766 file, also serial), `tmp-940-shots/` (`test_user_bubble_chips_940.py` only, distinct filenames, one worker via `loadfile`). `docs/design/640/78/gold/before-after/cover.webp` is read by two tests, not written.

`GATE_NODE_UNIT_JSON`: xdist 3 does not collect on the controller. Each worker collects the full selection and writes a private `*.gwN` report; the controller copies one complete report onto `GATE_NODE_UNIT_JSON` after that worker finishes collection. Workers never write the shared path, so the gate's `#724` count is the whole selection, not a shard. The same report's `collected` field is what the stage prints (summed across pure / Playwright / serial buckets).

## No spend (#712)
Every pytest stage runs under `env -u WAVESPEED_API_KEY -u KIE_API_KEY GATE=1`. With `GATE=1`, `tests/conftest.py`
removes the paid keys and patches `socket.connect`/`getaddrinfo` so only localhost (mock servers, vite, playwright) is reachable;
any other host raises `GateNetworkBlocked`. Each stage prints `duration=Ns`. Parallel workers are on by default when `pytest-xdist` is installed (see above); `loadfile` keeps each module on one worker.
