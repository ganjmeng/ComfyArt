# #45 内置 Local 的 Usage 对照

`361578e3` 和 `fe87574` 都在原生 Chromium 的内置 Local 模式复现同一现象。一张两行报价卡只确认一次，回环供应商只收到静帧和动画各一次提交，`/comfyart/usage?include_unknown=1` 仍展示四条。本轮沿用真实应用的审批、JSON-RPC MCP、画布命令和 Usage 查询，规划回复与供应商均为本机替身。外部提交和新增真实费用均为零。 [正式 Draft #1174](https://github.com/ganjmeng/ComfyArt/pull/1174)

## 固定候选与输入

| 候选 | 源码树 / dist 树 | 供应商替身返回的文件 | 结果 |
| --- | --- | --- | --- |
| `361578e3277800a08764a503c5bf30c144061d10` | `4bca0d28ad778f18a93ea5ae9447fa72373c6c4b` / `dc70599da7de4e04cb7d4ec7e0a0f554edace14c` | 历史原始 1664×2224 PNG，经应用缩放、裁切到 1536×2048。视频为历史原始 MP4 | 一次确认，两项交付，Usage 四行。 [原生回执](361578e-raw/native-package-evidence.json) |
| `fe87574a16dcd02151bc74118fd7eb66b86941a2` | `6c9de0eb8360fc779cf71460054dee529c1bdbcd` / `b71839828cf2ca18b1b480c53ac42d7f19a06246` | 同一 1664×2224 PNG 和同一 MP4 | 静帧回执未通过独立标准尺寸重算，动画未提交。该树的尺寸校验未执行重采样和文件重写。 [失败日志](fe87574-raw/browser.log.gz) · [尺寸校验代码](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/api/skill_size.py#L213) |
| `fe87574a16dcd02151bc74118fd7eb66b86941a2` | 同上 | 应用在历史真实运行中产出的 1536×2048 上板 PNG 直接作供应商替身响应。视频仍为同一历史 MP4 | 一次确认，两项交付，Usage 同样四行。此用例隔离 Usage，正常裁切证据见第一行。 [原生回执](fe87574-usage/native-package-evidence.json) |

三组回放使用同一 103 字桐灯 brief 和归档问答，以及 6 秒、3:4、关闭音频、首尾使用同一落板静帧的交付条件。历史原始 PNG、已上板 PNG、MP4 的 SHA-256 分别为 `994283b32545e44edf934cf989d0baf7e74bc5b8d3e5c60a06db7272a39da1e6`、`75b8555ade578f4fda2aa088cf9d530f201e50ec6acebfe0cb16d40a43ea881e`、`64c19896216fbc9886b5fc6323f41827b13c7eb36be22faa9751c06ee2dad3d8`。两个成功实例显示相同的视觉文件，浏览器确认视频 834×1112、6.041667 秒、循环开启，原片无音轨。历史签名 URL 与真实任务均未请求、上传或重提。 [历史静帧](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/still-original.png) · [历史上板 PNG](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/still-placed-1536x2048.png) · [历史 MP4](https://github.com/ganjmeng/ComfyArt/blob/16b55d970314518ad68d6cd34ab107f3cba468b9/qa/animated-poster-live-361578e/video-recovery/motion-original.mp4)

## 两个任务对应的四条记录

成功回放分别观察到一个 `offline-still-1` 和一个 `offline-motion-1`，上传 multipart 一次。下表的任务列根据本机供应商提交和 MCP 步骤时序对应。内部估价行与供应商任务之间的持久关联缺失。金额为替身报价。 [机器可读对照](comparison.json) · [361578e 日志](361578e-raw/browser.log) · [fe87574 日志](fe87574-usage/browser.log)

| 本机任务 | Usage 工具与来源 | `361578e3` | `fe87574` |
| --- | --- | ---: | ---: |
| `offline-still-1` | `generate_image`，agent 第 3 步 | US$0.09 | US$0.09 |
| `offline-still-1` | `text_to_image`，GPT Image 2.6 Flare 提交报价 | US$0.09 | US$0.09 |
| `offline-motion-1` | `animate_image`，agent 第 5 步 | US$1.296 | US$1.296 |
| `offline-motion-1` | `image_to_video`，Seedance 2.0 提交报价 | US$1.296 | US$1.296 |

## 同一候选树的后续实现计划

1. 保留正式候选的尺寸校验和转码行为。复用 #1156 的 `AgentUsageLink` 与 `SqliteRunStore.add_usage_event(linked_admission=…)`。当前 `McpImageRun` 只在 managed 图像分支注入 `APPROVED_IMAGE_USAGE`，built-in 的 `_emit_mcp` 只送已批准模型和价格。存储层也把关联限定为 `generate_image`。 [Managed 准入](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/bot/mcp_image_run.py#L323) · [Local 派发](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/bot/local_llm.py#L3034) · [持久关联](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/api/run_store_sqlite.py#L181)
2. `agent_loop.paid_gate` 已存下当前批准行的 `event_id`。`LocalLlmProvider._emit_mcp` 在服务端登记该准入事件和本次工具，绑定实际聊天、项目、消息、运行、批准行及当前存活的 turn。由 `mcp_post` 在内置鉴权完成后交接服务端生成的短期引用，向同一条浏览器命令传递可信准入。浏览器与模型都无需提交可任意替换的 Usage 事件编号。静帧复用 `ImageSubmission.usage_admission`。动画同样用现有命令归属和准确的落板来源核对领取时机，再将关联交给供应商提交层。 [准入持久化](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/bot/agent_loop.py#L1370) · [MCP 鉴权](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/api/mcp.py#L295) · [命令记录](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/api/mcp_commands.py#L153)
3. 在供应商实际接受任务后，用现有 `_record_submit_usage` 精确关联任务报价和相应的静帧或动画准入行。保留两份底层记录和 `usage_list` 对接受、未确认回执的展示规则，同一个任务重放要复用原关联。核对实际持有人、工具角色和同一个 run 的 event，避免两个报价相同的独立任务互相覆盖。 [提交报价记账](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/api/wavespeed.py#L3152) · [Usage 展示](https://github.com/ganjmeng/ComfyArt/blob/fe87574a16dcd02151bc74118fd7eb66b86941a2/api/wavespeed.py#L3460)
4. 在合并后的同一源码与前端树回放一次 Start、真实尺寸原件、两次本机提交与两条可见 Usage。增加第二条涨价、真实 Stop、已提交后丢回执、重放、审批引用跨聊天或轮次伪造的针对性用例，验证仍沿用原有批准与记账状态。保留现有 managed 同任务凭证、未知费用和防重提检查。 [现有 managed 对照](https://github.com/ganjmeng/ComfyArt/blob/1613307b7119c5779e2827f53d19b4d5b83a9897/qa/offline1138-usage-link-fe87574/REPORT.md)

## 本机回放

`replay/runner.patch` 与先前 `361578e3` 的回放夹具相比，只改变候选固定元数据、复跑路径参数和静帧文件选择及摘要校验。历史大文件仅链接，报告目录不含原始和上板媒体文件。`POSTER_ARCHIVE` 指当次的原始归档目录，包含 `live-6s-361578e-corrected/` 和 `recovery-live-6s-361578e/`，和先前已封存的回放使用同一份输入。 [对照脚本](replay/test_archived_package.py) · [运行器差异](replay/runner.patch.gz)

```bash
POSTER_CHECKOUT=/path/to/clean-fe87574-checkout \
POSTER_ARCHIVE=/path/to/comfyart-1138-authorized-replay \
POSTER_PLACED_STILL=/path/to/still-placed-1536x2048.png \
POSTER_QA_OUT=/path/to/new-loopback-output bash replay/run-archive.sh
```

省略 `POSTER_PLACED_STILL` 即可重跑 `fe87574` 的真实尺寸反例。期望在 `Placed PNG differs from independent recomputation of the upstream still` 停止，并观察到没有动画提交。`361578e3` 使用之前独立封存的验收脚本和原始 PNG。 [原始尺寸回放与截图](../offline1174-archive-lineage-361578e/REPORT.md)
