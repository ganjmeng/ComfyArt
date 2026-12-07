# #39 换装主干同步后的回归修复

精确候选 `bc05342a` 的旧原始门禁命中 17 个当前主干既有失败，并在 #687 的中文浅色和英文深色多出 2 项。旧同产物组合 `04143ad5` 消除了全部 17 项，6,575 单测通过、26 跳过，E2E 213/215。两个新增 E2E 的失败堆栈均为 `interior-architectural-visualization` 双语测试标签查表缺失。

`bac1ee28f102353958159e098272f2e60ab3ccd1` 恢复主干既有双语标签一行。源树 `3f9e46ea3168fa3441d1942826c5a3db3994f595`，前端产物树保持 `6f2e4a1d2b6e27b4fa31f18a016f00dc2cbc5319`。两项定向 Chromium 测试通过，换装原生 Chromium 回放 1/1。支持组合 `d380010473d8605fa1beb538a997f566d09696e9` 保留前一版组合和精确候选历史，应用同一测试补丁。两条新门禁仍需核对托管原始报告。

- [旧精确托管门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47800933044)
- [旧同产物托管门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47801213102)
- [修复后精确托管门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47803856766)
- [修复后同产物托管门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47803863235)
