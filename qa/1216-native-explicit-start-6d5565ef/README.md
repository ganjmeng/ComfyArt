# #1216 · 低于默认阈值的显式确认与单图交付

候选 `6d5565ef23345760618d65f889c018bc22cfd943` 使用提交中的 dist `74d0b8fd4e5b19d719248280999ebab5097191b7`。Chromium 从稚拙手绘插画的技能广场入口提交固定 1:1 简报，保留黑白线稿选项，无参考图。脚本规划器调用共享 `quote_plan.require_confirmation`。本机固定价格显示为 10 积分，应用默认确认阈值为 50 积分。

确认前没有生成请求。点击「继续生成」后，原生答复返回 HTTP 202 `['start']`。浏览器和本机模拟供应商各收到一次匹配请求。两边使用同一 `midjourney/text-to-image` 路线、固定提示与 1:1 比例。回合完成并落板一张 `1024×1024` PNG。

用画布右键菜单的「下载」取得 PNG。模拟供应商返回的文件、画布资源与浏览器下载逐字节相同，SHA-256 均为 `9e4af5cd55f1e01346762549ea6b659f131551e1aac127159da9dd40e2d683b6`。仅回环网络，真实供应商调用和新增费用均为零。 [机器回执](receipt.json) · [Chromium JUnit](browser.xml)

| 原生 10 积分确认卡 | 原生画布收到一张模拟交付 |
| --- | --- |
| ![确认前画布为空，等待明确同意](quote-confirmation.png) | ![带 MOCK TRANSPORT 标记的合成传输夹具落板](mock-canvas-delivery.png) |

蓝色 **MOCK TRANSPORT** 图是本机程序绘制的合成 PNG，只用于验证请求、画布交付和下载。实际插画效果与账务另见 [#1213 实付记录](https://github.com/ganjmeng/ComfyArt/issues/1213)。 [合成 PNG](synthetic-transport-fixture.png)

## 回放

使用精确 `6d5565ef` checkout 中已提交的 dist 和已安装的测试依赖。脚本用系统 Chromium 与 C 层回环隔离，自动移除临时浏览器目录。可通过 `COMFYART_QA_PYTHON`、`COMFYART_QA_PYTHONPATH` 和 `COMFYART_QA_CHROMIUM` 指定本机路径。

```bash
bash fixture/run.sh /path/to/ComfyArt /tmp/comfyart-native-start
```
