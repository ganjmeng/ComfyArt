# #1096 HTTP Continue keeps the approved banner ratio and reference

The fixture runs the real chat send, quote answer and Continue endpoints. It saves an actual SQLite checkpoint after Start and before any generation. Continue starts the same run and the simulated model issues a fresh Generate call with 16:9. The browser-to-job boundary is replaced by a local harness. The production WaveSpeed HTTP route passes the exact inputs to a loopback supplier. There are no real supplier calls or costs.

| Exact commit | Same chosen board | Different board | Legacy checkpoint with blank goal |
| --- | --- | --- | --- |
| `995726dbb08f4e4098e74fb37163d0066eb8dbb9` | One POST at 2048×1152 (16:9), one paid event | Zero POSTs and paid events | One POST at 2048×1152 (16:9), one paid event |
| `3a03eb76bf77f079939c1813f14947576d9a0689` | One POST at 2048×878 (21:9), one paid event | Zero POSTs and paid events | Zero POSTs and paid events |

Both runs captured the same 21:9 approval and the original model's 16:9 draft. The candidate keeps the exact board reference and uses the restored raw user goal. Its strict prepared-row check refuses ambiguous legacy input and different references. The scope is one stage-two banner with a saved approved quote. This fixture does not test final supplier imagery. [Fixed input](fixed-inputs.json) · [Baseline machine record](baseline-995726d.json) · [Candidate machine record](candidate-3a03eb7.json)

## Reproduce

Install the repository's normal Python test dependencies. The command copies only tracked runtime, test and locale paths from the given commit to a disposable directory, then adds the outside probe there. It makes no changes to the source checkout. The model transport is scripted and the provider fixture uses loopback. The optional `LOOPBACK_GUARD` used on the review machine additionally denied all off-loopback sockets.

```bash
PYTEST_PYTHON=/workspace/.comfyart-test/bin/python \
  LOOPBACK_GUARD=/tmp/comfyart-1134-gate.2cvBhFYy/loopback.so \
  bash reproduce.sh /workspace/scratch/comfyart-1096-main-sync/ComfyArt \
    3a03eb76bf77f079939c1813f14947576d9a0689 /tmp/comfyart-1096-candidate-proof
```

Use `995726dbb08f4e4098e74fb37163d0066eb8dbb9` and a different output directory for the baseline. Its two expected regression failures have exit status 1. The candidate run passed all three cases. [Runnable probe](test_banner_resume_audit_1096.py) · [Baseline pytest log](baseline-995726d.log) · [Candidate pytest log](candidate-3a03eb7.log)
