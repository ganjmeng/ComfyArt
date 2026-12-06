# #1111 正式源码原版门禁

`befc01bd07e4ad4b7dd70d3460183d5bf9bd2787`，源码树 `103671f5256c432088f21e700940c2792e76d4b4`，前端树 `d09c118b3c2981d19cedaa551082cdbf3fa68e87`。Ubuntu 22.04 安装依赖后，在仅回环网络运行原版 `scripts/gate.sh --require-node`。

| 源码 | UNIT 通过/收集 | UNIT 跳过 | E2E | 退出 |
| --- | --- | --- | --- | --- |
| 裸主干 `9db92755` | 6516/6547 | 26 | 202/214 | 1 |
| 正式 `befc01bd` | 6572/6603 | 26 | 202/214 | 1 |

正式源码的 17 项失败与裸主干逐项相同，新增 0 项。TypeScript、Vite 通过，462 项 Node 检查。对照的首次自动合并组合暴露 #1160 的帧历史接口仍按单个报价键读取，包装报价现提供实际锚点键和旧版兼容键。独立对照 `5db8160f` 对齐两处接口后通过 211 项定向测试，保持同产物并在单独运行原版对照门禁。

[正式 Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47666570573) · [差异](failure-comparison.json) · [正式结果](exact.json) · [裸主干结果](main.json) · [兼容对照](https://github.com/ganjmeng/ComfyArt/actions/runs/47668221864) · [对照定向日志](../1111-comparator-5db8160/comparator-focused-fixed.log) · [同提交画布回放](../product-packaging-native-befc01b/REPORT.md)
