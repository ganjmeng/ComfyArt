# M21 正常 Composer 上传与项目参考的排查

真实原生截图使用 `96f4db4aaef380229a08b23be729048365fa6491`、dist `bd7f04ec71091a69c724d06eb642885e5afe6fce`，SHA-256 `070ad5e61c38901b9956b27c1a2e1d2fcc2635dbd6814af22e4848c5c8ec1b9e`。回放用正常 Composer 文件输入先后选源视频、辅助图和主图，每次等待相应附件出现。截图中仍可见两个独立图片附件，画布中后导入的主图占据源视频正中。 [原截图](before/native-mixed-quote.png) · [原生回执](before/evidence.json) · [逐个上传调用](https://github.com/ganjmeng/ComfyArt/issues/1098)

## 碰撞与现有候选

- `96f4db4` 的 `Composer.tsx` 让普通文件输入调用 `uploadRefs`。在 `src/agent.ts:54–74`，视频和图片都按当前视口的同一个中心计算左上角。最大显示宽度为 512。同中心的两张小图完全叠压，且覆盖更大的视频中央。文件与形状仍分别创建。此行为与混合报价顺序无关。 [精确源码](https://github.com/ganjmeng/ComfyArt/blob/96f4db4aaef380229a08b23be729048365fa6491/src/agent.ts#L54)
- #1210 `af552455b25185f400fe626cae2e66a475ecb031` 已直接修改同一个 `uploadRefs`，使落板图片、视频及音频均使用现有 `freeSpot`。首件保留视口中心，后件避让现有画布边界。已有原生回归覆盖普通 Composer 批量双 PNG 和旧 Reference 的逐次添图，逐字节验原件并可独立命中。该回归未包含已有视频的 M21 三次上传。 [现有 Draft](https://github.com/ganjmeng/ComfyArt/pull/1210) · [现有原生用例](https://github.com/ganjmeng/ComfyArt/blob/af552455b25185f400fe626cae2e66a475ecb031/tests/test_e2e_reference_placement_911.py)
- #1196 `22078216d1b358fa172a6f1ca838ce940eb1a7e8` 已使 Agent 模式同一入口的图片上传在画布分支之前进入 Project Reference 及草稿，源视频仍放在画布。按这一候选的语义，M21 应表现为一个视频形状、两个草稿图片及两个项目参考。#1217 `8d0b0a0f5bb561c7db99f49ab675f11659401c7c` 保持这条上传路径，另使显式「放到画布」使用 `freeSpot`。 [#1196](https://github.com/ganjmeng/ComfyArt/pull/1196) · [#1217](https://github.com/ganjmeng/ComfyArt/pull/1217)
- `d90f0c18` 对普通 Agent 图片继承同一早退。当前仍实际落板的直接图像/视频模式图片和 Agent 视频、音频继续走居中分支。需要保留这些直接落板路径时，可以单独复用 #1210 的 `uploadRefs` 几何改动，只触及从准备分支返回后的落板路径。#1210 旧 Reference 的「发送到对话」落板以及自检行为不需要随这段移植。 [Reference 整合回执](https://github.com/ganjmeng/ComfyArt/blob/7cee24b65c1704909e26d8da0e71c1e66a5c4367/qa/911-reference-quote-integration-d90f0c18/README.md)

## M21 混合引用复跑范围

原回放以画布上的两张图片形状获取两个控制 ID。项目参考候选应从真实发送请求的 `refs` 取得已附加原图的 `loose:N` ID。此次先传辅助、再传主图，发送顺序应为辅助 `loose:0`、主 `loose:1`、源视频 `shape:…`。报价与提交的 `reference_images` 则明确按 `[loose:1, loose:0]`，源视频独立留在 `reference_videos`。原 M21 后端 `reference_video.prepare` 使用用户消息保存的 ID、类型及本地源绑定，能够识别按相同格式保存的 loose 附件。端到端验证仍需逐个比对原字节和确认前零供应商操作。 [旧回放](https://github.com/ganjmeng/ComfyArt/issues/1098) · [原视频报价绑定实现](https://github.com/ganjmeng/ComfyArt/blob/96f4db4aaef380229a08b23be729048365fa6491/api/reference_video.py#L172)

完整三方尝试以 `9db92755` 为基准，`96f4db4` 与 `d90f0c18` 在 `bot/local_llm.py` 的四个确认/提交分支、`bot/plan_quote.py` 的两块确认文案以及生成 dist 有冲突。前端源文件三方无冲突，可以单独用合成前端 + 精确 M21 后端复跑入口，不代表完整报价后端组合通过。初次完整检出含大型文档在 `docs/design/411` 后遇磁盘写满，已清理这份部分检出。完整冲突列表单独保留。 [三方输出](merge-tree.log)

