# #1184 standalone hosted offline gate

Exact `abaf51b3` reproduced all 17 fixed main baseline failures, with zero new failures and zero missing baseline failures. The same-dist shared integration passed the original offline gate with all 215 E2E cases. The formerly intermittent Chinese and English Claude Code paid-cap cases added zero failures to either job. [GitHub Actions run 47737440457](https://github.com/ganjmeng/ComfyArt/actions/runs/47737440457)

| Variant | UNIT, including serial | E2E, including serial | Original gate exit |
| --- | --- | --- | --- |
| Exact candidate | 6,528 passed, 26 skipped, 5 inherited failures | 202 passed, 12 inherited failures | 1 |
| Shared integration | 6,549 passed, 26 skipped | 215 passed | 0 |

Both jobs passed TypeScript and the frontend build, and ran 462 Node tests. The normalized comparison preserves all exact failure identities. [Comparison](evidence/comparison.json) · [Exact stdout](evidence/exact/stdout.log) · [Shared stdout](evidence/integration/stdout.log)

## Exact inputs and official artifacts

| Variant | Source | Tree | Job |
| --- | --- | --- | --- |
| Exact candidate | `abaf51b3d5249b2e5c5f28650cbf7c10a2a41015` | `db3f49a3ca1e2438ec91f9f0bd233275cd7c0654` | [146360676094](https://github.com/ganjmeng/ComfyArt/actions/runs/47737440457/job/146360676094) |
| Shared integration | `cb4c4fb6bd21eeb2d8ab493e0d94d54d7fca2914` | `14f871376fc3e885fcb21d8e5180db462ddcdaa2` | [146360676418](https://github.com/ganjmeng/ComfyArt/actions/runs/47737440457/job/146360676418) |

Both variants used main's `dist` tree `74d0b8fd4e5b19d719248280999ebab5097191b7`. The shared candidate adds only the three known baseline repairs from `8b25a9675431bec62c420cb8263806a193969558`. The wrapper `3be90f5be94f03abd7e412f32df71ff4a5da93e3` adds one workflow on a test-only branch. Both jobs ran with a clean environment and loopback-only networking. [Pins](pins.json) · [Offline workflow](gate.yml)

| GitHub artifact | Verified ZIP SHA-256 |
| --- | --- |
| Exact `16024279626` | `cb2725f6541e8736d48999c1a709c95e92e40d80a82a85fb2b35ae6e5fa4898a` |
| Shared `16025405847` | `8f49dc2440c6d201cbe4c88e5ca578e1fbcbcce5ff34c7e2d1282fdf338f50c9` |

Both ZIP digests and CRCs passed verification, and their runtime source and tree matched the pins. The archive keeps the official ZIPs, metadata, and compact extracted summaries. [Artifact metadata](official-artifacts.json)

## Bilingual local replay

Ten ordinary batches with four `pytest-xdist` workers passed both Claude Code languages 10/10 each and passed 560 adjacent cases. The separate controlled-order diagnostic let the same already-received request run after the guard retired. Main accepted a fifth mock submission in each language. Exact `abaf51b3` refused both late calls, preserving four submissions per language. The replay includes the portable loopback and diagnostic source. [Replay evidence](../1184-stop-guard-replay/SUMMARY.md)
