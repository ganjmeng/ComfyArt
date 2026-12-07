# #39 换装双语回归修复后的完整门禁

精确候选 `bac1ee28` 和共享组合 `d3800104` 的前端产物相同，为 `6f2e4a1d2b6e27b4fa31f18a016f00dc2cbc5319`。两版均消除了此前 #687 中英文双语标签的两条新失败。三份官方 ZIP 的发布 SHA-256、CRC、源树和构建产物均核对。

| 运行 | 单测 | 端到端 | 失败比较 |
| --- | --- | --- | --- |
| [主干 47589009523](https://github.com/ganjmeng/ComfyArt/actions/runs/47589009523) | 6516 通过、26 跳过、5 失败 | 202 通过、12 失败 | 17 条已知 |
| [精确 47803856766](https://github.com/ganjmeng/ComfyArt/actions/runs/47803856766) | 6554 通过、26 跳过、5 失败 | 202 通过、12 失败 | 17 条主干已知，0 条新增 |
| [共享组合 47803863235](https://github.com/ganjmeng/ComfyArt/actions/runs/47803863235) | 6575 通过、26 跳过 | 215/215 通过 | 0，完整门禁通过 |

各目录的 `comparison.json` 保留官方 Artifact ID、SHA-256、阶段结果及失败身份。不在此归档重复存放官方 ZIP。精确 Draft #1119 尚待主干公共修复及正式验收。
