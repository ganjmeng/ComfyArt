# ComfyArt #1194 final hosted offline gate

Final candidate `a2979881` reproduced the 17 failures from the fixed main baseline and one previously documented intermittent #1183 failure. The same-dist shared integration passed all 215 E2E cases and had one UNIT failure, the English variant of the same #1183 race. Both jobs passed TypeScript and the frontend build. [GitHub Actions run 47733090464](https://github.com/ganjmeng/ComfyArt/actions/runs/47733090464)

| Variant | UNIT | E2E | Original gate exit |
| --- | --- | --- | --- |
| Exact candidate | 6,556 passed, 26 skipped, 5 fixed baseline failures, 1 intermittent failure | 202 passed, 12 fixed baseline failures | 1 |
| Same-dist shared integration | 6,577 passed, 26 skipped, 1 intermittent failure | 215 passed | 1 |

Counts include the serial buckets and 462 Node tests. The exact Chinese and shared English `test_s8_replay_claude_code_fifth_paid_submit_is_zero` cases each recorded 5 mock submissions against the expected 4. The paid MCP dispatcher, turn lifecycle, Claude Code adapter, and fixture match main `9db92755` byte for byte in both variants. The original #1110 hosted run and the controlled baseline replay documented the same ordering before #1194. The shared baseline repair bundle covers #1160, #1162, and #1164. [Known issue #1183](https://github.com/ganjmeng/ComfyArt/issues/1183) · [Original #1110 failure](https://github.com/ganjmeng/ComfyArt/actions/runs/47664083425)

The normalized comparison keeps #1183 as an extra identity relative to the 17-case fixed baseline. See [comparison.json](evidence/comparison.json), [exact UNIT trace](evidence/exact/UNIT.pure.log), and [shared UNIT trace](evidence/integration/UNIT.pure.log).

## Targeted recovery and Stop checks

The exact source passed 220 focused local cases. Cached and uncached bound Stop tests preserve `execution_interrupted`; they assert that the history route makes no provider poll, keeps a quoted amount when available, and retains unknown cost otherwise. [Exact local unit log](../../1194-local-a2979881/1194-a2979881-unit.log)

The separate #46 browser integration `46a24de9` includes the final `a2979881` source and passed the native recovery replay in 23.48 seconds. It preserved one receipt for the original recovered task across concurrent saves and a history reopen. A second already-open tab updated from `1/2` to `2/2` and displayed the frozen media without navigation. Recovery added zero quote, generation, upload, or planning calls. The browser scenario covers successful recovery and cross-tab presentation. The source tests cover Stop. [Native reproduction and pins](../../1194-realtime-history-46a24de9/README.md)

## Immutable inputs and official artifacts

| Variant | Source commit | Tree | GitHub job |
| --- | --- | --- | --- |
| Exact candidate | `a2979881cf49c32eb4d013d54ebb72e529ef05cb` | `30e06d70f8770adc44aced4b9f9a6e36b92b60f8` | [146346750871](https://github.com/ganjmeng/ComfyArt/actions/runs/47733090464/job/146346750871) |
| Same-dist shared integration | `ee1878b5490c0f4abe8f3707a1f949f949e8b969` | `70a51f97a09d0ba30533c2e3490a1dcb451d3fc9` | [146346751094](https://github.com/ganjmeng/ComfyArt/actions/runs/47733090464/job/146346751094) |

Both jobs used `dist` `c80170e091cd358d7ffd5949a7fd73448b6a99fe` and ran the original gate with a clean environment and loopback networking. The test-only wrapper is `e940e19551bac4b3bef843d9e31ed70c6cddb85d`. [Pins](pins.json) · [Offline workflow](gate.yml)

| GitHub artifact | Verified ZIP SHA-256 |
| --- | --- |
| Exact `16023670049` | `76fc664e27317438cda8e70ae0da00c43b7f9890262f1acd27b74e2a17726ca9` |
| Integration `16022149162` | `f77d1d975ab36eea08de63df1f2811b3d9737091bff62e4c655770419c54ff96` |

## Predecessor runs

| Candidate | Exact failure comparison | Shared integration |
| --- | --- | --- |
| [`85a854e4`](https://github.com/ganjmeng/ComfyArt/actions/runs/47730865093) | 17 fixed baseline plus 2 locale fingerprint cases | Same 2 fingerprint cases, E2E 215/215 |
| [`5a7f5fb9`](https://github.com/ganjmeng/ComfyArt/actions/runs/47731448849) | 17 fixed baseline | Gate exit 0, E2E 215/215 |
| [`bdaa6fd8`](https://github.com/ganjmeng/ComfyArt/actions/runs/47732131023) | 17 fixed baseline | Chinese #1183 only, E2E 215/215 |

The archive keeps each run's verified artifacts and comparison in its own directory. [85a comparison](../85a854e4/evidence/comparison.json) · [5a7 comparison](../5a7f5fb9/evidence/comparison.json) · [bdaa comparison](../bdaa6fd8/evidence/comparison.json)
