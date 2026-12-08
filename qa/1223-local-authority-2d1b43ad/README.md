# #1223 Local 版位授权回放

已发布 Draft 基线 `b9cce65e605a0b3cd7f5713fdb0a620db4639a17` 上的独立后端候选为 `9b3b88ea664cfcb3a649e8c5884c6e42bfa1f5ac`，完成摘要子提交为 `2d1b43ad7e84f2761e96c96e3f485001d664bac6`。两次候选沿用前端 dist `483dcd9ed6f4a5b1c152cbdd7715d680ae926f9c`。 [候选提交树](candidates.pins) · [两提交补丁](placement-authority.patch) · [Draft #1223](https://github.com/ganjmeng/ComfyArt/pull/1223)

| 同一回环场景 | 已发布 b9 `Draft` | 独立 2d1 候选 |
| --- | --- | --- |
| 无版位选择，模型主动报价 | 9 积分卡，Start 后模拟提交 4:5 | 0 取价、0 卡、0 提交 |
| 无版位选择，模型直接调用生成 | 隐式 9 积分卡，Start 后模拟提交 4:5 | 0 取价、0 卡、0 提交 |
| 旧 Feed 已答，较新投放 Ask 仍待答 | 9 积分卡，Start 后模拟提交旧 4:5 | 0 取价、0 卡、0 提交 |
| 用户直述终稿 Story、9:16，模型给 1:1 | 9 积分，报价与模拟提交 2048×2048 | 17 积分，报价与模拟提交 1152×2048 |
| 标准 Ask 选 Feed | 9 积分，报价与模拟提交 1638×2048 | 9 积分，报价与模拟提交 1638×2048 |
| Feed 改选 Story，然后报价 | 17 积分，报价与模拟提交 1152×2048 | 17 积分，报价与模拟提交 1152×2048 |
| Feed 价卡已出，Start 前改选 Story | 原取价一次，Start 后在生成前拒绝 | 原取价一次，旧 Start 即失效，0 生成 |
| 明确全组 9:16／独立锚点／未标阶段 | 9:16／1:1／4:5 | 9:16／1:1／4:5 |

`b9` 同一脚本 4 条目标失败、6 条对照通过。首候选 `9b3` HTTP 和相邻测试共 121 项通过，原有 Chromium 5 项通过。独立摘要断言又确认 `9b3` 的四条拒绝仍增加了“确认费用”或“生成图像”的完成记录。 `2d1` 修复这四条统计，10 条 HTTP 与同票、包装、#1144、#1027 合计 180 项通过。 [b9 JUnit](baseline-b9-final/results.xml) · [9b3 JUnit](candidate-9b3/results.xml) · [拒绝摘要红控 JUnit](summary-9b3-red/results.xml) · [2d1 JUnit](child-2d1/results.xml) · [9b3 独立 CI Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48087476332)

共享 Local 逻辑只对明确标记依赖版位的阶段检查授权。生效信号是当轮最新符合声明的普通 Ask 中的单一已答版位，或没有此类 Ask 时，当轮认证文本中明确肯定的终稿画幅、全局画幅或单独版位标签。选择待定、否定语句、问句、未经选择的比例和非终稿画幅会返回本地工具提示，模型可以继续发普通问询。报价和生成使用同一取值，实际选择变化后不得用旧 Start 生成。已启动的回环取价可以完成，但变化后的旧结果不再出新报价或追加计划；没有自动发起新报价。原有已真实接受的提交仍由付款回执路径处理。

共享聚合 `6d54b8d9` 已有同名 `latest_placement_answer` 与 `explicit_placement_ratio`。候选的普通 Ask 解析保留同一返回结构，明确校验已答状态。直述解析收窄为以上语法，拒绝普通说明中的单一数字或非肯定措辞。未来合并应保留一处共享解析与其测试，外部 Agent 仍须单独验证适配；本轮执行路径是 Local。旧消息及跨 Continue 恢复出的文本不授予新的版位，不在本轮引入持久化版位证明。

HTTP 夹具使用真实 Send、普通 Ask 创建与作答、用户 Start、产品 Local loop 和回环 WaveSpeed 价格及提交。画布 relay 以本机替身实现。Chromium 独立证据使用现有 AEROBREW 阶段原生协议及既有像素等价样本。所有请求限定本机，真实供应商调用与费用均为零。 [前轮原始 PNG 比较与 Lovart 历史证据](https://github.com/ganjmeng/ComfyArt/pull/1223)

## 复现 HTTP

在装有原项目测试依赖的 Cloud 工作区中，将 `PLACEMENT_AUDIT_SOURCE` 设为包含目标提交的 Git 对象库，将输出目录设到可写位置。 `PLACEMENT_AUDIT_EXPECT_DONE=1` 开启完成摘要控制。

```bash
PLACEMENT_AUDIT_SOURCE=/path/to/checkout/.git \
PLACEMENT_AUDIT_HEAD=2d1b43ad7e84f2761e96c96e3f485001d664bac6 \
PLACEMENT_AUDIT_OUT=/tmp/comfyart-placement-http PLACEMENT_AUDIT_EXPECT_DONE=1 \
bash fixture/run.sh tests/test_meta_ads_creative_director_911.py tests/test_product_packaging_flow.py \
  tests/test_quote_resubmit_1144.py tests/test_requote_and_void_1027.py
```

使用 `b9cce65e605a0b3cd7f5713fdb0a620db4639a17`、关闭摘要断言，并只运行夹具，即重现 4 条目标失败。使用 `9b3b88ea664cfcb3a649e8c5884c6e42bfa1f5ac` 保持摘要断言，追加选择器 `-k 'no-choice or pending-newer-choice or stale-feed-start'` 重现 4 条摘要失败。

## 复现 Chromium

将 `META_REPO` 指向包含目标提交与 dist 的仓库。回放使用已归档 Lovart 原始锚点及方向板，对正控临时移除 `caBX` 元数据，像素保持一致。若工作区夹具路径变化，通过 `META_ASSETS` 与 `META_ANCHOR` 指定。 [锚点原件回执](https://github.com/ganjmeng/ComfyArt/blob/f0c5a39056219453f9723d999c407ad7ea59474e/qa/1058-lovart-stage1a-original-recovery/anchor-recovery-receipt.json) · [方向板原件](https://github.com/ganjmeng/ComfyArt/blob/a7bda2ebc4c91539fac2528a74285f44e2f46496/911/lovart-ai/20261202-meta-ads/stage1-raw-2.png)

```bash
META_REPO=/path/to/checkout META_HEAD=2d1b43ad7e84f2761e96c96e3f485001d664bac6 \
META_OUT=/tmp/comfyart-placement-chromium META_ASPECT_PRICE=1 META_EXPECT_DEFERRED=1 \
META_EXPECT_SCOPE_GUARD=1 META_EXPECT_BOUND_LEAK=1 META_ORIGINAL=0 \
bash replay/run.sh tests/test_meta_mixed_answer_native.py
```

精确 `2d1` Chromium 5/5 通过，复用五条原断言和同 dist。阶段锚点与方向板保持各自画幅，Feed 终稿按人选版位。先同批问询再取价，以及已确认旧 Feed 后改选 Story 不提交，都有浏览器回执。 [JUnit](chromium-2d1/native.xml) · [旧卡与改选回执](chromium-2d1/stale-approved/receipt.json) · [混批回执](chromium-2d1/quote_plan/receipt.json) · [阶段与图像回执](chromium-2d1/stages/receipt.json)

![Chromium 中混批实际答复后的报价卡](chromium-2d1/quote_plan/visible-quote.jpg)

![Chromium 中实际改选 Story 后的旧卡拒绝](chromium-2d1/stale-approved/story-answer-after-older-approval.jpg)

![Chromium 中按阶段比例落板的回放](chromium-2d1/stages/staged-board-and-review.jpg)
