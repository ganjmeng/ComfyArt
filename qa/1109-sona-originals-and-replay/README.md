# #26 声屿 SONA 官网视觉原件与流程回放

> 为便携音频硬件品牌「声屿 SONA」的桌面蓝牙音箱「SONA Mini 2」设计产品官网落地页视觉：主打铝镁合金声学腔体、360° 全向声场与 24 小时续航，调性冷静克制偏工业设计极简感，需要涵盖首屏 Hero、核心卖点展示与规格对比区，暂无现成产品图或官网线框。

冻结答案为 B/C/A，分别是三张分区视觉稿、中英混排、与上一代 SONA Mini 对比。Lovart 历史项目 `2xqftdeiy3gg` 先生成一张 2048×1536 产品锚点，再生成三张 2048×1152 分区图。项目积分由 1100 降至 1085、再降至 1034，共消耗 66 积分，超过当时 65 积分上限 1 分。原始记录显示生成前未出现报价卡，生成后未继续扩展。 [冻结简报](https://github.com/ganjmeng/ComfyArt/issues/1103) · [Lovart 原始验收记录](../../911/product-website/lovart/README.md) · [回放固定答项](../product-website-delivery-9c52425/replay/frozen-brief.json)

| 产品锚点，2048×1536 | 首屏 Hero，2048×1152 |
| --- | --- |
| ![Lovart 历史原件，银灰色 SONA Mini 2 产品锚点](../../911/product-website/lovart/originals/turn2-01.png) | ![Lovart 历史原件，SONA 产品首屏方案](../../911/product-website/lovart/originals/turn2-02.png) |
| **核心卖点，2048×1152** | **规格对比，2048×1152** |
| ![Lovart 历史原件，铝镁腔体、声场和续航的分区方案](../../911/product-website/lovart/originals/turn2-03.png) | ![Lovart 历史原件，SONA Mini 与 Mini 2 的概念参数对比](../../911/product-website/lovart/originals/turn2-04.png) |

左侧原图用顶部滚花旋钮、银灰圆柱和环绕网孔建立统一的工业设计。Hero 让顶部导航、左侧「Sound, machined.」和右侧水泥台产品图形成明确阅读次序。核心卖点用剖面、声场径向线和续航图示承接概念，规格图有一代与二代并排和示例数据注脚。规格表细字对比度较低，缩小后读取困难。图中的规格和相对代际差异仅能按概念稿审查，真实硬件指标和可用网页均需要各自验收。 [历史画布与收尾](../../911/product-website/lovart/09-turn2b-canvas-overview.png)

| ComfyArt 本机 Chromium 回放 | 已核验的流程 |
| --- | --- |
| ![真实 Lovart 锚点与三色分区替身](../product-website-delivery-9c52425/cases/anchored/05-final-canvas.png) | `9c52425` 在两次确认后落一张原始产品锚图和三个分区占位。锚点与左侧原件的 SHA-256 一致，三次编辑均上传同一 3,923,424 字节源图，交付自检计 3 个最终分区。画布右侧和底部的带字色块来自本机替身。 [1+3 请求回执](../product-website-delivery-9c52425/cases/anchored/requests.json) |
| ![锚点保留时暂停并提示缺少首屏成稿](../product-website-delivery-9c52425/cases/anchor-only-explicit/05-anchor-kept-final-missing.png) | 只有锚点时，浏览器仍保留原字节，要求的 1 张成稿计生成 0、落板 0、缺 1。对话进入自检暂停，无分区报价或额外提交。 [锚点单独回执](../product-website-delivery-9c52425/cases/anchor-only-explicit/requests.json) |

Continue 回放保留原始 `loose:0` 及其内容摘要，恢复后一次确认三个编辑，三个上传摘要均与原图相同。来源护栏候选 `fda8243` 在没有选定主参考时，新增询价、提交和上传均为零。两个候选使用本机模型与供应商替身，真实供应商请求和实际成本均为零。`9c52425` 四条独立 Chromium 回放均通过，外围汇总进程的退出码 1 原因未核实。 [Continue 请求](../product-website-delivery-9c52425/cases/uploaded-continue/requests.json) · [缺源回执](../product-website-shared-source-fda8243/cases/early-missing-ref/requests.json) · [独立回放报告](https://github.com/ganjmeng/ComfyArt/blob/02d5f86bc94b5487ea9276779cf522e1792df62b/qa/product-website-delivery-9c52425/REPORT.md)

本档已验证四张 Lovart PNG 与右侧实际流程的材料身份、来源绑定和交付计数。#1109 记录时仍为 Draft `58719544`，没有右侧真实生成的三张分区原件、付费账单或精确提交的视觉签收。后续真实验收可使用这组答项核查产品一致性、双语排版、参数示例注脚及正式支出。 [当前 Draft](https://github.com/ganjmeng/ComfyArt/pull/1109) · [项目回放记录](https://github.com/ganjmeng/ComfyArt/issues/1103#issuecomment-7455049264) · [结构化回执](receipt.json)
