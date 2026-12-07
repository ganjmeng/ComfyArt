# ComfyArt #1195 hosted offline gate

Candidate `bca5e57918c28fb711b1069fa1884f64fb7d0d5a` has two new packaging E2E failures, in English and Chinese. Both jobs rejected generation before any upstream submission when the reference was omitted. The shared product guard returned plain text where the packaging skill expects the existing `missingSkillParams` payload. The fixture stopped at this response and never exercised its valid-reference branch. [GitHub Actions run 47725396701](https://github.com/ganjmeng/ComfyArt/actions/runs/47725396701)

| Gate variant | UNIT | E2E | Gate exit | Baseline comparison |
| --- | --- | --- | --- | --- |
| Exact candidate | 6,523 passed, 26 skipped, 5 failed | 200 passed, 14 failed | 1 | All 17 inherited failure identities and 2 new failures |
| Shared integration | 6,544 passed, 26 skipped | 213 passed, 2 failed | 1 | The same 2 packaging failures |

Both variants passed TypeScript and the frontend build and included 462 Node tests. Counts include the serial buckets. The predecessor `dbfb0d3f` had the same 17 inherited exact failures and a green same-dist integration, including 215 E2E passes. [Predecessor run 47724226448](https://github.com/ganjmeng/ComfyArt/actions/runs/47724226448)

The two new failures are `test_fullapp_packaging_upload_card_reject_and_valid[en]` and `[zh]` in `tests/test_skill_param_guard_e2e_956_957.py`. The full normalized failure identities and runner versions are in [comparison.json](evidence/comparison.json). See [exact E2E trace](evidence/exact/E2E.pure.log) and [shared E2E trace](evidence/integration/E2E.pure.log) for the request and response details.

## Immutable inputs and verified artifacts

| Variant | Source | Tree | GitHub job |
| --- | --- | --- | --- |
| Exact candidate | `bca5e57918c28fb711b1069fa1884f64fb7d0d5a` | `be27816056443368daf7408a6a9d76ea1bc92762` | [146322400383](https://github.com/ganjmeng/ComfyArt/actions/runs/47725396701/job/146322400383) |
| Shared integration | `c19b377dd96199cc7292420e8c4500154ad2166f` | `ef5b7e5fccfbb4573dbff55629078489f7c16e5c` | [146322400700](https://github.com/ganjmeng/ComfyArt/actions/runs/47725396701/job/146322400700) |

Both use `dist` `b6054dd78485c72025f73d800a164dc00e3fa741` and run the original hosted gate with loopback only. The test-only wrapper is `6c15b4279ed4cbefa8f19daf287e8f96ebf35552`. The shared bundle `8b25a9675431bec62c420cb8263806a193969558` supplies the #1160, #1162 and #1164 gate repairs. [Build pins](pins.json)

| GitHub artifact | Verified ZIP SHA-256 |
| --- | --- |
| Exact `16019922409` | `33ab667cafcf371abf30f12f3e353574d01da1addc30f9f1355053288e42999f` |
| Integration `16019298629` | `7f1bcfc4d36bd68eedbeb25e1a627d935a8c270163ba87f7f7c8d98b6e0d634d` |

## Separate local comment coverage

The candidate ran 10 comment Chromium cases with mocked providers, with 9 passes. The remaining direct comment case expects terminal timeout copy from a mock that stays in `processing`. Base `9db92755` produced the identical assertion failure after aligning the test mock with the configured 2.6 edit model. Three existing #873 contract tests passed on that base, covering later delivery after the local cap, history backfill, and provider-reported timeout. The original hosted E2E selection excludes these direct comment cases.

The direct comment test set was `tests/test_e2e_comment_edit.py tests/test_e2e_comment_agent_199.py`. The baseline case was `tests/test_e2e_comment_edit.py::test_comment_edit_failure_and_timeout_are_reported[timeout]`, run with a scratch-only model adapter. [Candidate local log](comment/local-comment-final.log) · [Baseline local log](comment/local-main-timeout.log)
