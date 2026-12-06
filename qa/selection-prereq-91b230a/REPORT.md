# Lease candidate on the official #1100 base

| Object | SHA |
| --- | --- |
| Official parent | `04ce5e378c292b83d89046fe6e116a6cc8c29f0d` |
| SQLite expiry fence | `38ba49098984dd3fff2b577d7a2e27bca8bf40b9` |
| Local run ownership heartbeat | `91b230a0df8125d700652d4e7e377194fef2bf30` |
| Candidate tree | `ae0313f597621b86647ab0c2e2460f2c6c6ef2ba` |
| Shared dist | `e3b98d45348a7b7222b320075bc2f4287c257f87` |

The two cherry-picks applied without conflicts. Their stable patch IDs match `98878c34` and `cb1528fd` respectively. The prior candidate remains pinned. The isolated new worktree is `ComfyArt`, with a clean tracked status and the existing shared dependency directory linked for pytest's preflight. No refs or remotes were updated.

25 passed in 3.97 seconds. The suite exercised loopback HTTP Send, real quote-confirm behavior across expiry, Start once, Stop with zero submissions, authenticated Continue protection, and independent new Send. SQLite tests covered exact-boundary and later rejection, atomic pending Usage writes, ownership takeover, and repeat-safe replay. The standalone exact-clock probe reported zero new Usage rows at expiry. [Pytest](official-lease.log) · [JUnit](official-lease.junit.xml) · [Clock probe](official-lease-store-expiry.json)

```sh
GATE=1 LD_PRELOAD=/workspace/scratch/comfyart-1090-main-sync/loopback.so \
  /workspace/.comfyart-test/bin/python -m pytest -q \
  tests/test_continue_quantity_1100.py tests/test_agent_budget_391.py tests/test_agent_budget_391_el.py \
  -k 'test_owned_continue or lease or pending_checkpoint_and_usage or crash_after_pending or continue_resumes_without_redoing_steps or two_concurrent_continues or restart_resume_is_idempotent or concurrent_reservation or paid_reservation or refund_and_legacy_units' \
  --junitxml=../official-lease.junit.xml
```

All requests stayed on loopback. This evidence covers the lease slice on top of the official #1100 candidate. It does not constitute selected-source integration or a hosted gate result.

Independent exact review verified that stalled work inside the run keeps its lease, unexpected exceptions end heartbeat activity, and an old owner loses write access after takeover. Provider setup can await discovery or history summary before entering this heartbeat scope. Candidate choice authority must be written only in the active run, under the active-lease predicate.
