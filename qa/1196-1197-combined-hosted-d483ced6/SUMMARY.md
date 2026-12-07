# Combined reference and recovery offline gate

Exact combined candidate `d483ced6` passed the complete original `scripts/gate.sh hosted911 --require-node` run. TypeScript and the frontend build passed, UNIT passed 6,619 tests with 26 skipped, and E2E passed all 215 tests. The run included 462 Node tests and the serial buckets. `GATE_EXIT=0` with zero failures. [GitHub Actions run 47742253344](https://github.com/ganjmeng/ComfyArt/actions/runs/47742253344/job/146375891976)

| Input | Pin |
| --- | --- |
| Candidate | `d483ced6824cdd2ffb8c4bbe37e6b4e963fe68af` |
| Source tree | `3fc8fcc8ba57a706e3677f50ce85fdadbc3b3537` |
| Dist tree | `c1896d7d6819d2e6b4058d8f40a98142ce508bd3` |
| Test-only workflow wrapper | `bdf8d2aad6cdf5b813f8024cd7e7c12198a27139` |

The candidate combines #1196 project references, #1197 recovered delivery, the #1184 paid MCP lifecycle fix and shared gate repairs through `038468db`, and #1193 photo-split behavior. The wrapper adds one workflow and runs one exact job in an isolated network namespace with loopback only and a clean environment. [Pins](pins.json) · [Workflow](gate.yml)

Official artifact `16026734004` has verified SHA-256 `9919cd43512801f7d98f57267a3a8e19381306ff9df8d1f4ddecfa5267a643a1`. The archive CRCs and runtime source/tree were also verified. [Official metadata](exact-artifact.json) · [Counts and normalized comparison](evidence/comparison.json) · [Gate stdout](evidence/exact/stdout.log)

The same exact candidate separately passed 185 targeted tests, two native Chromium scenarios covering original reference lineage and live recovered delivery, and the direct memory locale assertion. [Native replay with screenshots](../reference-recovery-combined-d483ced6/REPORT.md) · [Targeted tests](../reference-recovery-combined-d483ced6/targeted.log) · [Memory locale check](local-memory-locale.log)
