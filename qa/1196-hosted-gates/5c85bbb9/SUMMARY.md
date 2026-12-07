# ComfyArt #1195 final hosted offline gate

Final candidate `5c85bbb9` matched all 17 known main failure identities, with zero new failures and zero missing baseline failures. The same-dist shared integration passed the full original gate, including all 215 E2E cases. The Chinese and English packaging cases that failed at `bca5e579` passed in both final jobs. [Final GitHub Actions run 47727477717](https://github.com/ganjmeng/ComfyArt/actions/runs/47727477717)

| Variant | UNIT | E2E | Original gate exit |
| --- | --- | --- | --- |
| Exact candidate | 6,523 passed, 26 skipped, 5 inherited failures | 202 passed, 12 inherited failures | 1 |
| Shared integration | 6,544 passed, 26 skipped | 215 passed | 0 |

Both passed TypeScript and the production build and ran 462 Node tests. Counts include the serial buckets. The normalized identities, runtime versions, and gate logs are in [comparison.json](evidence/comparison.json), [exact stdout](evidence/exact/stdout.log), and [integration stdout](evidence/integration/stdout.log).

The exact packaging replay checks a missing authenticated image reference, zero upstream submissions, the structured `missingSkillParams` feedback, and successful generation with the valid reference. The targeted browser replay passed both languages in 14.13 seconds. The focused local unit run passed 345 tests. [Browser replay log](../local-5c85bbb9/reference-structured-packaging.log) · [Local unit log](../local-5c85bbb9/reference-5c85bbb9-unit.log)

## Source and artifact integrity

| Variant | Source commit | Tree | GitHub job |
| --- | --- | --- | --- |
| Exact candidate | `5c85bbb9d6dd6eb23ae21efac69ed712351bf614` | `3016f2642f99938105c87a32abcdc87c07ad58eb` | [146328964541](https://github.com/ganjmeng/ComfyArt/actions/runs/47727477717/job/146328964541) |
| Shared integration | `a5bd0d689eafba65acbc7c41d5dc4e6bac1baebb` | `bc380b033a8809f43582549f7a1234b7176e5b8b` | [146328965060](https://github.com/ganjmeng/ComfyArt/actions/runs/47727477717/job/146328965060) |

Both jobs used `dist` `b6054dd78485c72025f73d800a164dc00e3fa741`. The shared integration adds the #1160, #1162 and #1164 repairs from `8b25a9675431bec62c420cb8263806a193969558`. The test-only wrapper is `13026f552435052cb00b4e657f7fa0fbbfd641d7`. Both ran the original gate with loopback networking and a clean environment. [Pins](pins.json) · [Offline workflow](gate.yml)

| GitHub artifact | Verified ZIP SHA-256 |
| --- | --- |
| Exact `16020801932` | `e1852555d64cbef7861fec1803e52e52f6691e6f246c668f359a4ad979174dc6` |
| Integration `16020961354` | `e6c2a64378d786b6c415420ddf23b281c8a3aa922207a05010cf0c85cdd48149` |

Historical evidence remains separate for the initial reference-preparation candidate and the bilingual structured-feedback regression. [Run 47724226448](https://github.com/ganjmeng/ComfyArt/actions/runs/47724226448) · [Run 47725396701](https://github.com/ganjmeng/ComfyArt/actions/runs/47725396701) · [Prior local comment fixture reproduction](../bca5e579/SUMMARY.md#separate-local-comment-coverage)
