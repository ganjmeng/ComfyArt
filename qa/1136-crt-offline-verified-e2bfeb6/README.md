# #43 PULSE-84 原件与离线流程核验

Lovart 归档真图是单张 2048×1536、4:3、3,995,427 字节的 PNG。原始记录显示，第一轮问询提交前后余额均为 830，第二轮选 B 4:3 后由 GPT Image Sunburst 生成一张，余额降至 815，实扣 15 积分。先前界面显示的 730 是首次问询完成前的余额刷新。复核使用冻结原件，SHA-256 为 `7cc5d66e5e32824dc8969cf01c0e0c7bc0b7f702092792b81b656a592507ee6a`。 [Lovart 归档原件](../../911/lovart-ai/crt-interface/originals/final-01.png) · [当时的问询与余额记录](../../911/lovart-ai/crt-interface/notes.txt)

## ComfyArt 原生流程

PR #1136 当前候选为 `e2bfeb6cca4a7ea6fe93e4038469bec97b49b38e`。同一个纯文 brief 的原生 Chromium 回放中，一轮问询含三题、三格自填、零预选。脚本提出两条各五张的生成候选，报价收敛为一条。点击一次原生 Start 返回 HTTP 202，回环供应商只收到一次 `midjourney/text-to-image` 请求，画幅为 `4:3`，MCP 规格和模拟画布均为单张 2048×1536。实际外部供应商调用为 0。画布截图中的纯色图仅用于核对工作流和尺寸。 [当前 PR](https://github.com/ganjmeng/ComfyArt/pull/1136) · [同提交原生回执](../offline1136-fullapp-aggregate-f8f18d4/crt-exact-evidence.json)

| Lovart 历史真图画布 | ComfyArt 模拟交付画布 |
| --- | --- |
| ![Lovart PULSE-84 历史真图画布](../../911/lovart-ai/crt-interface/08-final-canvas.png) | ![ComfyArt 尺寸核对纯色占位](../offline1136-fullapp-aggregate-f8f18d4/crt-exact-mock-canvas.png) |

2026-12-06 的归档记录记载 WaveSpeed 对 `midjourney/text-to-image` 的单张 4:3 只读报价为 US$0.10。模拟确认卡显示的 1 积分来自本机夹具。此包归档既有供应商报价记录，原始报价响应未入包。右侧实付成品、任务关联账单、视觉验收与正式签收待验。 [原门禁报告](../1136-crt-original-gate/REPORT.md)

## 全量门禁

精确候选与已知主干的 17 项失败逐一匹配，新增 0 项。加入 #1160、#1162、#1164 的同前端产物集成 `fadd861a76b2e9e4a4023e780c16c7a1c5a6529c` 通过 6,577 项 UNIT、216/216 E2E，跳过 26 项，退出 0。两个官方 ZIP 的 SHA-256 已核对，运行日志记录的源码和源码树也与回执匹配。 [精确门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47702959551) · [同产物门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47703083417) · [结构化回执](receipt.json)

离线复核原件、截图和回执字段。

```sh
python -B qa/911-visual-cases/check_replays.py crt-interface
```
