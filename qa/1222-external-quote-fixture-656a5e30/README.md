# Plan quote fixture repair

The original [2e4e62ff Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48084779066) found one UNIT assertion still requiring the previous four-argument queuePrompt call in `tests/test_plan_quote_235.py`. Its E2E cases, TypeScript, and Vite build passed. The direct child `656a5e3007051325d870bd822ac6752e4fb2102f` updates only that test assertion to account for the existing optional external browser-approval argument. It preserves all existing Local confirmation checks and the same frontend dist `074810d8df6fdd7c71e2fa8a53056cb38482fa37`.

The exact original single case fails locally and the repaired case passes. The related Local plan, external content, external placement, source and retry suites pass 124 cases. The existing same-dist external Chromium replay is archived [with the original receipt and screenshots](../1222-external-placement-2e4e62ff/README.md). [Exact child Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48088705794).

Run the original and repaired local tests from this directory using the existing local Python QA environment. Set `QUOTE_FIXTURE_SOURCE` to a Git checkout containing both commits, and optionally set `QUOTE_FIXTURE_OUT` to the directory for new JUnit files.

```sh
bash verify.sh red 2e4e62ff tests/test_plan_quote_235.py::test_card_reuses_the_confirm_component_and_skips_the_second_dialog
bash verify.sh green 656a5e30 tests/test_plan_quote_235.py::test_card_reuses_the_confirm_component_and_skips_the_second_dialog
bash verify.sh adjacent 656a5e30 tests/test_plan_quote_235.py tests/test_external_content_quote.py tests/test_external_meta_placement.py tests/test_local_placement_refs.py tests/test_local_placement_price.py tests/test_quote_resubmit_1144.py
```
