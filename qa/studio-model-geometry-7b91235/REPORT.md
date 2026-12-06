# #1107 Studio apparel default geometry

Candidate `f1524255eae9d22ba3f26a1c6b039327a56d4cf5` is a local, clean child of `31975d0156a5402ea141923f78f0ce467be766be`. Tree `7d7a8e5d0c6bd2d29bc5f5b1cdccc58239d1d639` and unchanged dist tree `5522485abbd6adf5c374bde6d3849072daa66659`.

`bot/skill_output.py` uses the existing registered 3:4 ratio for the Studio apparel row once the shared geometry normalizer finds no explicit chat ratio or pixel size. Numeric 1:1 and 4:5 text and exact requested pixels take precedence. The active row keeps one output, and the no-chat normalization keeps explicitly supplied geometry and the existing trusted ratio marker. Outdoor and hanging are test prompts, no scene terms are used to choose the fallback.

`tests/test_studio_model_911.py` verifies preparer, real `quote_route` input and repeat geometry normalization on five briefs. It also checks direct pixel and marker inputs. `tests/test_ai_model_ask_911.py` updates only the Studio fallback expectation while keeping existing Ask/other-row controls. `tests/test_product_packaging_flow.py` updates the audited shared-file pin. The ratio-only patch makes no frontend changes.

## Offline verification

- Identical new assertions on the baseline: 6 failed, 2 passed, 12 deselected. See `default-ratio-baseline.log`.
- Candidate eight-module loopback suite: 282 passed, 1 skipped. See `default-ratio-loopback.log` and `default-ratio-loopback.junit.xml`.
- No provider calls. Existing optional Node cases were disabled by the command.

```sh
env GATE=1 COMFYART_SKIP_NODE_TESTS=1 \
  LD_PRELOAD=/workspace/scratch/comfyart-1090-main-sync/loopback.so \
  /workspace/.comfyart-test/bin/python -m pytest -q \
  tests/test_studio_model_911.py tests/test_pin_args_size_lock_920.py \
  tests/test_skill_output_982.py tests/test_994_ratio_audit.py \
  tests/test_product_packaging_flow.py tests/test_ai_model_ask_911.py \
  tests/test_clothing_swap_911.py tests/test_skill_sunburst_size_tolerance_911.py \
  --junitxml=../evidence/default-ratio-loopback.junit.xml
```

## Separately observed approval-resume boundary

Current inline Ask answers arrive in the tool transcript. This slice relies on the existing user text and trusted direct ratio marker and does not extend the provenance of a selected Ask answer. A no-socket probe separately found that the inherited Continue endpoint passes an empty `provider_text` and both approval matchers allow the original model argument key as a fallback. The probe prepared and priced a square image with mocked price, stored one approved row, serialized/restored real RunContext, and compared normalization with the empty new user text that Continue uses. The original raw call becomes 3:4 and passes both approval matchers even though the real route inputs show a different aspect. See `default-ratio-resume-probe.log`. This is adapter-level evidence and does not claim a provider POST or browser reproduction. Preserve exact saved raw goals only on Continue and guard authoritative geometry on opted-in rows before releasing this resume path.

## Follow-up verified on the normal Continue API

The separate local child `7b91235fb93a12ec2cac3e85dcfc9bc09347335b` has tree `5925e828a5f44880f292da74fdf184c0310c114e` and the same dist tree. `bot/local_llm.py` uses an opted-in row's exact `TurnRequest.goal_text` on a fresh request. On Continue, it uses only the original SQLite goal of the matching run, owner, project, workspace and lease. The original model argument key cannot authorize altered prepared geometry on Continue. If the original text cannot be verified, a resumed paid call or new quote is refused before any new price request. Direct calls that have no chat are unchanged; inline Ask transcripts are still outside this geometry source.

`tests/test_studio_model_resume_911.py` uses the real `/send`, quote card answer, SQLite pause and `/continue`; the model and browser are scripted, and WaveSpeed receives actual requests on a loopback fixture. The current-source case preserves the original 1:1 1024² and exactly one 1:1 supplier mock POST with the same garment. A changed saved goal sends zero supplier mock POSTs. A missing saved goal sends zero supplier mock POSTs, pricing requests or paid Usage for both implicit attempts and `quote_plan`. The exact f152 pre-fix baseline sends 3:4/2k in all three direct cases. Only the negative re-quote case was omitted from baseline because the old version waits on a second Start.

- `ratio-resume-candidate.log` and `ratio-resume-candidate.junit.xml`: 4 passed on exact `7b91235f`.
- `ratio-resume-baseline.log`: 3 expected failures and 1 deselected on exact `f1524255` with the same audited test.
- `ratio-resume-wide.log` and `ratio-resume-wide.junit.xml`: 353 passed and 1 skipped on 11 modules. This run included `test_studio_model_resume_911.py`, `test_quote_resubmit_1144.py` and `test_agent_budget_391.py` in addition to the original eight modules. The exact rerun above used the sealed test's assertion order.
