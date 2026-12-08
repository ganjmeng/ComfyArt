# Local 参考图编辑的同轮版位变更

隔离候选 `5941a9b77753a62b63d9372426806238d7d27baa` 的父提交为 `0af27ddd9a7f0f7c6eadaa33a79cb7706d62490c`。前端 dist 沿用 `074810d8df6fdd7c71e2fa8a53056cb38482fa37`，无需编译。修改只涉及共享 Handoff 检查、Local 版位快照及供应商等待回归。 [组合原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48090999595) · [修订原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48094417579) · [Pin 与源码树](source.pins) · [候选补丁](local-placement-handoff.patch)

| 同一会话内的事件顺序 | 0af 基线 | 5941 隔离修复 |
| --- | --- | --- |
| Feed 4:5 已答，75 积分 Start 后，浏览器 relay 发出请求前改答 Story | 200，旧 1638×2048 双参考提交一次 | 400，零供应商上传、零提交 |
| 已取得双参考最终报价，产品收到报价前改答 Story | 200，旧 4:5 提交一次 | 已完成两次免费上传，400，零提交 |
| 已取得上涨至 120 积分的最终报价，产品收到报价前改答 Story | 旧 4:5 续价卡出现，点 Start 后旧帧提交一次 | 400，零提交，旧帧不出续价卡 |
| 120 续价卡已经出现后改答 Story | 旧卡 Start 后零提交 | 旧卡 Start 后零提交 |
| Feed 保持已选，价格稳定或明确确认同一帧续价 | 各提交一次 | 各提交一次 |
| 模拟供应商已经收到 POST，响应 503 等待解码时改答 Story | 一次已发请求，记录 unknown | 一次已发请求，记录 unknown，未重发 |

顺序由现有普通 Ask、用户 Start、Local 工具、MCP、浏览器执行接口和本机 WaveSpeed 替身共同记录。加锁后的终端检查使用已发的 Ask ID 与其比例，续价传递同一份快照。外部 MCP 利用同一 active scope 检查，浏览器原有的费用授权字段继续专用于它的运行确认路径。没有声明依赖版位的编辑继续使用原有流程。实际供应商调用和费用均为零。 [基线 JUnit](baseline-final/results.xml) · [修复与相邻 JUnit](fixed-5941/results.xml) · [涨价红回执](baseline-final/exact-price-rise.json) · [涨价修复回执](fixed-5941/exact-price-rise.json) · [已发请求回执](fixed-5941/provider-posted-503.json)

同一测试脚本在基线复现三条产品失败、四条对照通过。候选连同相邻的旧编辑、恢复、外部 MCP 及回执检查合计 185 项通过。

## 复跑

`fixture/run.sh` 默认读取固定组合基线。需要现有测试依赖和 C 编译器。脚本从 Git 对象提取待测源码、清空继承环境并限制网络到回环。

```bash
HANDOFF_RACE_OUT=/tmp/local-placement-baseline bash fixture/run.sh

HANDOFF_RACE_REPO=/path/to/checkout \
HANDOFF_RACE_REV=5941a9b77753a62b63d9372426806238d7d27baa \
HANDOFF_RACE_OUT=/tmp/local-placement-fixed bash fixture/run.sh \
  tests/test_fallback_provider_handoff.py tests/test_external_content_quote.py \
  tests/test_external_meta_placement.py tests/test_local_placement_refs.py \
  tests/test_local_placement_price.py tests/test_quote_resubmit_1144.py \
  tests/test_meta_ads_creative_director_911.py
```

浏览器与其构建沿用上一轮验证环境。Local 原生阶段夹具使用已归档 Lovart 锚点和方向板的像素等价样本。默认位置在脚本中，变更时通过 `META_ASSETS`、`META_ANCHOR` 指定。外部组通过真实 HTTP MCP 接入，宿主客户端与供应商是离线回环替身。

```bash
META_REPO=/path/to/checkout META_HEAD=5941a9b77753a62b63d9372426806238d7d27baa \
META_OUT=/tmp/local-placement-chromium META_ASPECT_PRICE=1 META_EXPECT_DEFERRED=1 \
META_EXPECT_SCOPE_GUARD=1 META_EXPECT_BOUND_LEAK=1 META_EXPECT_PROVIDER_REPRICE=1 META_ORIGINAL=0 \
bash chromium-fixtures/local/run.sh tests/test_meta_mixed_answer_native.py

bash chromium-fixtures/external/replay.sh /path/to/checkout \
  5941a9b77753a62b63d9372426806238d7d27baa /tmp/external-placement-chromium
```

同 dist 的原生 Chromium 回归 Local 5/5、外部 MCP 6/6。Local 正控保持锚点、方向板和已确认终稿各自的画幅，旧卡改选用例零提交。外部原有费用、改选、换图、涨价和 503 未知路径通过。截图是相邻的原生浏览器回归。上方表格的精确等待竞态使用独立回环夹具证明。 [Local Chromium JUnit](chromium-local/native.xml) · [外部 Chromium JUnit](chromium-external/browser.xml)

![Local 的旧报价确认后改选 Story](chromium-local/stale-approved/story-answer-after-older-approval.jpg)

![外部执行中改选版位后安全拒绝](chromium-external/placement-changed/03-after-user-decision.png)
