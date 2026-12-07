# ComfyArt #1194 same-dist paid MCP support trial

The original offline gate passed after adding the existing #1183 and #1184 paid MCP lifecycle fixes to the shared integration. UNIT passed 6,590 cases and skipped 26, including 462 Node tests in the full run. All 215 E2E cases passed. TypeScript, the frontend build, and the gate returned success. [GitHub Actions run 47735217111](https://github.com/ganjmeng/ComfyArt/actions/runs/47735217111/job/146353560509)

The original `a2979881` matrix remains separately archived. Its exact job recorded 17 fixed baseline failures plus the Chinese intermittent #1183 fixture. The shared job recorded the English variant of the same intermittent failure. Each recorded a fifth mock submission after the four-call cap. The support trial adds the known lifecycle fix in an isolated integration, and uses the same `dist` and original gate scripts. [Original matrix and baseline comparison](../a2979881/SUMMARY.md)

| Input | Pin |
| --- | --- |
| Product candidate | `a2979881cf49c32eb4d013d54ebb72e529ef05cb` |
| Original shared integration | `ee1878b5490c0f4abe8f3707a1f949f949e8b969` |
| Added paid MCP support | `abaf51b3d5249b2e5c5f28650cbf7c10a2a41015` |
| Support integration | `038468db82c1e27bd404de68fe5891ad3240904f` |
| Support tree | `63756fa20d79c4267e3b07b10c632365254ebd3c` |
| Shared `dist` tree | `c80170e091cd358d7ffd5949a7fd73448b6a99fe` |
| Test-only wrapper | `a360f3822ad53819cb5dfb38267b05f089fc2546` |

The clean integration matches the tree produced by applying the literal three-commit paid MCP patch to the original shared integration through a temporary Git index. The wrapper adds one workflow on a test-only branch. [Pins](pins.json) · [Offline workflow](gate.yml)

The exact #1184 stack previously passed 72 core and 193 adjacent tests. The native approval race held the approved tool, invoked the actual Stop endpoint, and then released the tool. Both language variants reached zero mock browser commands and zero metered units, with existing receipt controls passing. [Exact stack verification](../comfyart-1110-paid-cap-fix/REPORT.md#1184-ui-stop-while-a-tool-awaited-approval) · [Core JUnit](../comfyart-1110-paid-cap-fix/ui-stop-core.xml)

Official artifact `16023722008` has verified SHA-256 `3f2e3ef956984cd5de81e437874d7bf850572d74ec53385f5dc8cf3199c8b60a`. The runtime commit and tree match the wrapper inputs. [Artifact metadata](integration-artifact.json) · [Gate stdout](evidence/integration/stdout.log)
