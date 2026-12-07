# #1149 多画幅修复的两条完整门禁

精确候选 `fcee11d6` 与组合 `cb3c1198` 使用同一个前端产物 `c8dc779f88c58a2c8ba2d8fe1be2f6d8d3c937e6`。两个官方归档均核对 SHA-256、ZIP CRC、源树和产物。联测仅叠加已有 #1160/#1162/#1164 公共修复。

| 原版 Gate | 单测 | E2E | 与裸主干官方原报告对照 |
| --- | --- | --- | --- |
| [精确 47806655446](https://github.com/ganjmeng/ComfyArt/actions/runs/47806655446) | 6,564 通过、26 跳过、5 失败 | 202 通过、12 失败 | 主干 17 个既有失败，新增 0 |
| [共享同产物 47806662571](https://github.com/ganjmeng/ComfyArt/actions/runs/47806662571) | 6,585 通过、26 跳过 | 215/215 通过 | 既有失败全部消除，退出 0 |

品牌阶段计数的 Agent Loop 与 Local LLM 两条在 [主干 47589009523](https://github.com/ganjmeng/ComfyArt/actions/runs/47589009523) 的官方原报告中存在，已在同产物组合修复。各目录的 `comparison.json` 保留官方 Artifact ID、SHA-256 和失败身份。精确 Draft 的正式发布仍待公共修复和签收。
