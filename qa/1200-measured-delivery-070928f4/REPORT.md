# #1200 普通参考图编辑的请求尺寸与交付尺寸

使用相同的冻结原始参考和已购买的棚拍 PNG，复跑普通 Agent 的一行 18 积分确认。原生 Chromium、Local Agent、MCP、画布、供应商适配器均参加回放。规划和供应商响应由回环夹具提供，无外部调用、重新生成或新增费用。 [原实付回执](../1108-paid-full-capture-5eb2cd61/receipt.json) · [上游报价绑定回放（7f779a84）](https://github.com/ganjmeng/ComfyArt/blob/7f779a84aaddf7d414a13f0a76239c9df971e040/qa/1198-approved-reference-edit/README.md)

| 检查 | 修复前 `d6170daf` | 候选 `070928f4` |
| --- | --- | --- |
| 请求 | 3072×4096，3:4，Sunburst Edit 4K 档、一个内容参考 | 相同 |
| 一次原生确认、一次原图上传、一次回环生成提交 | 通过 | 通过 |
| 原始下载及浏览器解码 | 2480×3312 PNG，存档 SHA-256 一致 | 相同 |
| 普通 `wait_generation.delivered_size` | 缺失 | 2480×3312 |
| 聊天完成行 | 声称 3072×4096 | 显示 2480×3312 |
| 另起的一行下一次请求 | 3072×4096 | 3072×4096 |
| 画布选中原件的尺寸标签 | 2480 × 3312 | 2480 × 3312 |
| Chromium | 在最后尺寸断言复现失败 | 通过 |

![候选原生报价标示请求 3072×4096 和 4K 档](01-requested-3072x4096.png)

| 修复前聊天与画布 | 候选聊天与画布 |
| --- | --- |
| ![旧版聊天称 3072×4096，画布标签显示原件 2480×3312](red/03-canvas-actual-pixels.png) | ![候选聊天和画布标签均显示 2480×3312](green/03-canvas-actual-pixels.png) |

供应商协议发送 `aspect_ratio=3:4`、`resolution=4k`，未声称提供精确 3072×4096 像素的供应商尺寸字段。PNG 实测为 2480×3312，像素比约分为 155:207（约 0.74879），比请求的 3:4（0.75）小约 0.16%。两边均确认为已生成并放置一张图。等待回执的已放置形状及 URL 与同一浏览器素材关联。参考原图 SHA-256 `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4`。交付 PNG SHA-256 `5b4591a6d9eb72e5a1fec5532f8c003ac3ccdf7f7a524a48e4b488c4b31dac38`。 [旧版回执](red/receipt.json) · [候选回执](green/receipt.json) · [复跑说明](fixture/README.md)

候选完整标识 `070928f41cf5d26dc6d575690fa1a9b5621007db`，tree `2023da7fe48afcf977df0110f44123b3e8847ff0`，dist `4268f209ddceedee519f6e6b474af5cb3c0cfaa3`。

定向测试 297 项通过。候选源码、树与 dist 固定在相同托管工作流，网络命名空间仅开启回环。 [定向日志](targeted.log) · [原版门禁运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47764946896) · [候选总回执](receipt.json)
