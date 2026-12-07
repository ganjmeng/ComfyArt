# #1196 项目参考独立复核

| Lovart 冻结成品态 | ComfyArt 桌面成品态 |
| --- | --- |
| ![Lovart 原照和用途在专用栏，蜡笔肖像在画布](../../911/lovart-ai/crayon-sketch/06-turn2-canvas.png) | ![ComfyArt 原照、用途说明与历史成品](../project-reference-preparation-bca5e579/04-canvas-output.png) |

两侧截图可直接核对原照与用途在项目参考栏，衍生成品在画布。构图上，Lovart 的主体下置且留白较大，奶油纸纹和暖黄配色克制。ComfyArt 的同源历史成品取景更紧，面部线条更密，赭黄块更明显。此处使用此前真实原件。新增证据来自同一原图在 ComfyArt 的浏览器交互、供应商入参及回执链。 [蜡笔原件及账务](https://github.com/ganjmeng/ComfyArt/pull/1132)

| 验收观察 | 证据与范围 |
| --- | --- |
| 参考准备到交付 | 上传即进入项目参考栏，桌面 `@` 可选回，触屏选用后返回草稿，显式落板操作独立。历史实付原件与浏览器交付的 SHA-256 一致。身份 `content` 和风格 `style` 各由一条实际 Chromium 流程验证，经一次原生生成确认。 [#41 桌面与手机](../project-reference-preparation-5c85bbb9/README.md) · [#14 风格](https://github.com/ganjmeng/ComfyArt/tree/db663f03f6a7e37777a498570afdf2a75108bf37/qa/style-transfer-reference-5c85bbb9) |
| 同项目及跨项目 | 双文件拖放、取消、删除和画布原件复用的可信事件通过。粘贴与项目 A/B 隔离回执模拟浏览器粘贴事件，覆盖同一账户在两个项目的参考栏及附件状态。普通项目切换后恢复的是已保存参考与用途，返回 A 时草稿为空。 [拖放回执](../project-reference-drop-5c85bbb9/REPORT.md) · [跨项目回执](../project-reference-isolation-bca5e579/REPORT.md) |
| 同一原图的多个用途 | 参考卡允许复制并各自备注。草稿以原图 URL 去重，再选同一原图时保留后选用途。已有两组原生回执覆盖每图单用途和分别引用不同原图。 [选中项源码](https://github.com/ganjmeng/ComfyArt/blob/5c85bbb9d6dd6eb23ae21efac69ed712351bf614/src/agent.ts#L33-L39) |
| 精确候选 | Draft `5c85bbb9` 的裸门禁复现主干 17 项既有失败。同前端产物的共享集成 `a5bd0d68` 为 6,544 项单测通过、26 跳过、E2E 215/215。 [精确候选与对照官方作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47727477717) |
| 最终组合 | `d483ced6` 额外纳入生成恢复、照片对半及共享付费入口，完整门禁 6,619 项单测通过、26 跳过、E2E 215/215。两个独立 Chromium 回放无外部请求。 [组合回执](../reference-recovery-combined-d483ced6/REPORT.md) · [组合官方门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47742253344) |

本次复核使用冻结 Lovart 完成态截图。键盘、拖放、触屏和刷新回执来自 ComfyArt；当前范围也不包含跨账号文件权限、系统剪贴板权限或 ACP 实模型。Draft 的 QA、设计、工程、产品发布签收仍无公开记录。共享依赖合入后的主干放行待验。 [精确 Draft](https://github.com/ganjmeng/ComfyArt/pull/1196)

## 普通项目原生剪贴板补验

精确 Candidate `5c85bbb9` 另验真实 Ctrl+V。应用仅上传一次，保存字节与粘贴事件原件一致。刷新后参考与用途仍在，普通草稿附件归零，`@` 重新引用原图，无重复上传。普通文本沿用原生粘贴。 [原生证据](../project-reference-native-clipboard-5c85bbb9/README.md)
