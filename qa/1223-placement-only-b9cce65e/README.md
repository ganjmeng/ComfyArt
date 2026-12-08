# #1223 版位阶段回归 · Draft b9cce65e

这次 Draft 从 `61fbbe9e` 快进到 `b9cce65e`。提交范围含两个共享后端文件和两个测试文件。Local Agent 从已答版位取当轮有效画幅，保留阶段之间的不同构图。询问与报价同批出现时，等人实际作答后才取价。Feed 批准后改选 Story，旧批准下零生成提交。前端 dist 与前一 Draft 字节一致。 [Draft #1223](https://github.com/ganjmeng/ComfyArt/pull/1223) · [源码树与构建](candidate.pins) · [4 文件补丁](placement-only.patch)

| 当前路径 | 前 Draft `61fbbe9e` | 当前 Draft `b9cce65e` |
| --- | --- | --- |
| 混批后中段报价 | 4:5 Feed | 阶段方向板 16:9 |
| Feed 原批准后实际改选 Story | 一次 4:5 回环生成提交 | 零生成提交，模型收到应重新报价的结果 |
| 方向板和终稿独立画幅 | 工程夹具可随规划吞入版位 | 锚点 1:1、板 16:9、已选 Feed 终稿 4:5 |

用同一冻结 AEROBREW 简报、产品内真实作答和浏览器画布。脚本提供规划结果和回环供应商响应。203 项定向通过、1 跳过，5 项 Chromium 通过。旧 Draft 的两项 Chromium 控制复验按上表预期通过。此轮真实供应商提交和新增费用为零。 [定向 JUnit](focused.xml) · [旧 Draft 回执](previous/stale-approved/receipt.json) · [当前 Draft 回执](native/stale-approved/receipt.json) · [Chromium JUnit](native/native.xml) · [精确原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48083385143)

![前 Draft 混批后的报价卡](previous/quote_plan/visible-quote.jpg)

![当前 Draft 确认前报价和答复](native/quote_plan/visible-quote.jpg)

![当前 Draft 用历史图作画布阶段回放](native/stages/staged-board-and-review.jpg)

两份阶段图来自已归档的 Lovart 原件。正向回放只移除临时副本的 PNG provenance 附属块 `caBX`，两图尺寸、色彩模式和全部解码像素逐字节一致。原文件未写入。原字节路径仍复现独立 [#1181](https://github.com/ganjmeng/ComfyArt/pull/1181) 的错误格式识别，留有同提交 JUnit。外部 Agent、真付费最终稿同案和角色审批继续单独核验。 [像素核验](fixture-pixels.json) · [原字节负控 JUnit](original-png-dependency/native.xml) · [冻结原图](https://github.com/ganjmeng/ComfyArt/tree/a7bda2ebc4c91539fac2528a74285f44e2f46496/qa/1058-meta-ads-originals) · [方向板原 PNG](https://github.com/ganjmeng/ComfyArt/blob/a7bda2ebc4c91539fac2528a74285f44e2f46496/911/lovart-ai/20261202-meta-ads/stage1-raw-2.png)

下面是同阶段历史真实结果。Lovart 锚点为 2048×2048，历史 ComfyArt 锚点为 1831×2289，仍存在光环、握带和字标差异。新版同案成品须独立审图。

![Lovart 与 ComfyArt 历史真实锚点](comparisons/historical-real-anchor-pair.jpg)

![Lovart 与 ComfyArt 历史真实方向板](comparisons/historical-real-board-pair.jpg)

## 复跑

将 `META_REPO` 指向包含两提交和 dist 的 Git 仓库，将 `META_ASSETS` 指向包含冻结资料和 Lovart 方向板的归档副本，将 `META_ANCHOR` 指向工作区留存的原始 `0PGh26UHyYI15K7l.png`。公开证据含 [锚点原生取回回执与 SHA-256](https://github.com/ganjmeng/ComfyArt/blob/f0c5a39056219453f9723d999c407ad7ea59474e/qa/1058-lovart-stage1a-original-recovery/anchor-recovery-receipt.json)。回放使用 Chromium 和仓库 pytest 依赖，夹具的动态拦截器只允许本机回环。固定 Python 与 Cloud 夹具路径见脚本。

```bash
META_HEAD=b9cce65e605a0b3cd7f5713fdb0a620db4639a17 META_ASPECT_PRICE=1 \
META_EXPECT_DEFERRED=1 META_EXPECT_SCOPE_GUARD=1 META_EXPECT_BOUND_LEAK=1 \
META_ORIGINAL=0 bash fixture/run.sh tests/test_meta_mixed_answer_native.py

META_HEAD=61fbbe9e43a3153a310073760d61d2ce749c11c8 META_ASPECT_PRICE=1 \
META_EXPECT_PREVIOUS_DRAFT=1 \
META_ORIGINAL=0 bash fixture/run.sh tests/test_meta_mixed_answer_native.py \
  -k 'quote_plan or prepared_ratio'
```

单独复现原字节分类依赖时，在当前 Draft 配置切换 `META_ORIGINAL=1` 并添加 `-k stages`。回放报告默认写入本地 publish 文件夹，可用 `META_OUT` 隔离。
