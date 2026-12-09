# #1226 · 同尺寸画板修改后的导出回执

基线 6ae8c4b54d546113f2218e8718a37f1db62b9ce9。首轮候选 4c944162808d5c4616efaa30483625fc325f29fd，tree 55c84dea434daa39919763df0a62b160c4a88be3，dist 4d4616b8e519c0f72333265e9bae6d7eb0cfb730。回放使用同一批野白电台实付原件、实际 Composer 和原生 Chromium 合成器。回环脚本仅决定工具顺序。Chromium 基线 1/1（22.03 秒），候选 1/1（27.71 秒）。模型、媒体供应商费用及媒体操作均为 0。

| 回合顺序 | 首轮候选 |
| --- | --- |
| 导出 A → 改 A 字层 → 导出 B | 暂停，只核实 B，A 在过期清单，提示重新导出已修改画板 |
| 导出 A → 改 A 字层 → 导出 B → 重导 A | 完成，两张核实 |
| 导出 A → 只改参考 C → 导出 B | 完成，A/B 仍与先前的归档原件逐字节一致 |

旧版把第一例判为完成。A 的两份 PNG 都是 2560 × 1440，修改仅限 [113,1208,1146,1275) 的可编辑文字。旧 A 的摘要以 6abf9ae5 开头；当前 A 的独立合成和同轮重导都为 88b7f7a12ef6a891960fc8125465f82390395a75c0e2499ceaf4365e8139c1a3，逐字节相同。A 的内容印记随编辑变化，B 的内容印记在三例保持一致，原图层与原资产完整记录未变。真实新版 A 1× PNG 为 7,068,008 B。 [真实新版 A](native-1x/A-current.png) · [摘要清单](native-png-manifest.json) · [此前 A、B、C 的原生 PNG](https://github.com/ganjmeng/ComfyArt/tree/e69e238b530d5eaabd954c91cd43eea0800238b8/qa/1252-yebai-reference-native-exports-8742e526/native-1x)

共享测试宿主的上传桩给旧、新 A 复用同一本机 URL。测试在编辑前从真实返回 URL 取出并核对了旧 A 字节。不同 URL 时夹具会再读取旧文件，此次没有触发该检查。重新导出后已确认候选交付的数据就是正确的新版像素。

![实际 Chromium 反例的前后对照与真正导出的 A 图局部](screens/stale-a-comparison.jpg)

[旧版反例](screens/baseline-stale-a.jpg) · [新版反例](screens/candidate-stale-a.jpg) · [重导完成](screens/candidate-refreshed-a.jpg) · [只改 C](screens/candidate-only-c-edited.jpg)

[旧版原生回执](baseline/receipt.json) · [新版原生回执](candidate/receipt.json)

复跑使用真实仓库依赖、Chromium、Playwright 和 C 编译器。NAMED_EXPORT_SHARED 指向 fixture，NAMED_EXPORT_LOOPBACK 指向 fixture/loopback.c，NAMED_EXPORT_SOURCE 指向已归档实付 live 目录，NAMED_EXPORT_PRIOR_PNG 指向已有 2560 × 1440 A/B/C 原始 PNG。基线 launcher 为 fixture/run.sh，候选为 fixture/candidate/run.sh，参数依次传入精确检出、新证据目录、baseline 或 candidate、完整 SHA。全部运行限定在回环，截图中的钱包值来自本地媒体桩。

## 首轮额外检查

命名契约回放使用 ComfyUI 的同名文件约定，在同一浏览器中分别读取旧、新 PNG 的不同 URL，逐字节核对。 [隔离命名契约](upload-contract/README.md)

首轮真实 SONA 文字运行成功导出同一 1280×720 原生 PNG，定向版本回执在共享工具的长摘要中被截断。该回合因夹具文字步骤上限停止，七次实际请求实报 US$0.013752048，媒体任务为零。 [首轮终态、费用和实际截断](sona-live-hold/README.md)
