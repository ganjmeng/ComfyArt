# Portrait crop scope across Continue, #1108

Source starts at `934db3a5a32cb333e2490f1dd88dcb505a642c23`. The patch stack ends at `cbc092252f10eb866d6df45a27de64b129a8d992`, tree `c1e30dc3e8aa033fb8298be3d9681fdcec8599c9`. The tracked build tree is `6ff5491100ebee1933d6bbfb0c8939486af4497c` throughout.

- `b956ca6b84a5eb9f754281ac041b1ad6762e8d6a` stores the current typed portrait crops in `RunContext` after successful native `ask_user` or `portrait_studio_plan` within the server's active assistant message. Continue restores the crop list after owner, workspace, chat, project, and run lease checks. An explicit open answer remains open. A fresh send carries no checkpoint scope. The established verified upload policy bit stays in its original field.
- A protected Local quote validates each requested crop and rejects a second primary row with the same canonical crop before board verification, provider pricing, or confirmation. The quote can still contain distinct allowed crops. Unknown/freeform scope remains open. Relay retains the existing individual crop guard.
- `6b4c604d0cf5a5205895027fa89a7ca519cca851` tests `full` through the Canvas generator relay. Options A and C yield the exact confirmed crop refusal with zero submission and charge. Option B preserves the explicit full crop through dispatch. The previous A fixture expected full to pass and failed on the untouched base once the confirmed crop guard landed.
- `cbc092252f10eb866d6df45a27de64b129a8d992` requires the exact active assistant message for plan-only scope. Legacy archived answered-card lookup still considers only the latest exchange.

The real Local loop tests use a SQLite run store and fixture model and MCP responses. They cover the native C half-only answer, explicit no-ask `shots: ["half"]`, stale archived B, a different chat and owner, ordinary fresh send, and differently prompted repeat rows. The Canvas regression uses the real tool handler with a fixture browser relay. Supplier pricing, confirmation, and model calls are fixture-controlled. No provider or GitHub calls were made.

## Reproduction

From the exact checkout run `/workspace/.comfyart-test/bin/python -m pytest -q -p no:cacheprovider` with the following test files. `GATE=1`, `PYTHONDONTWRITEBYTECODE=1`, and a loopback-only network shim were used. Provider credentials were absent from the test environment.

- `tests/test_portrait_shot_scope.py`
- `tests/test_uploaded_image_source.py`
- `tests/test_single_image_source.py`
- `tests/test_approved_image_placement.py`
- `tests/test_portrait_studio_flow.py`
- `tests/test_portrait_studio_redo_one.py`
- `tests/test_skill_param_guard_956_957.py`
- `tests/test_agent_budget_391.py`
- `tests/test_product_packaging_flow.py`

The sealed checkout passed 592 tests in 68.34 seconds. The results are in `scope-final-cbc09225.log` and `scope-final-cbc09225.xml` beside this report.
