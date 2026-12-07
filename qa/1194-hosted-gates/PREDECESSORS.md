# #1194 predecessor gates

The initial candidate demonstrated the historical reload workflow. Standard CI and the original gate then identified two locale fingerprint failures. The accepted-label assertion was added without changing the rest of the fingerprints. The same rendered build passed the original shared gate once the assertions were aligned.

A separate native second-tab replay showed the real receipt reached the open browser and an authenticated GET returned it, while the stale-canvas guard left the message at 1/2. The next candidate allowed only read-only receipt updates in a stale tab and validated the live 2/2 history on unchanged page navigation. The final product candidate additionally reports an explicit stopped state for bound image tasks, preserving unknown settled charges.

| Historical product candidate | Exact candidate comparison | Same-dist shared integration |
| --- | --- | --- |
| [85a854e4](https://github.com/ganjmeng/ComfyArt/actions/runs/47730865093) | 17 known failures and 2 packaging locale-pin failures | 2 locale-pin failures and all 215 E2E passed |
| [5a7f5fb9](https://github.com/ganjmeng/ComfyArt/actions/runs/47731448849) | 17 known failures, 0 new failures | Exit 0 and all 215 E2E passed |
| [bdaa6fd8](https://github.com/ganjmeng/ComfyArt/actions/runs/47732131023) | 17 known failures, 0 new failures | All 215 E2E passed and one existing intermittent paid MCP Stop fixture failed |

The bdaa shared run's mock Claude concurrency case reproduced the previously tracked fifth-submit lifecycle race. [#1183](https://github.com/ganjmeng/ComfyArt/issues/1183) · [#1184](https://github.com/ganjmeng/ComfyArt/pull/1184)

[85a result](85a854e4/evidence/comparison.json) · [5a7 result](5a7f5fb9/evidence/comparison.json) · [bdaa result](bdaa6fd8/evidence/comparison.json) · [Cross-tab red](../1194-realtime-history-fa84b472/REPORT.md) · [Cross-tab green](../1194-realtime-history-cc4c874c/REPORT.md)
