# #37 LinkedIn C · 原生裁切回放

精确候选 `940e6df2e7a69820cd85f102ce93c4de076650bd` 在 Chromium 打开既存的统一左线 C 试排。快照来自 `be92db9d` 的原始回放，付费方向板纹理 `f1095f42…` 保留同源资产 ID，实际裁片为 `[715,1046,1115,1334)`。全图 1584×396，新 1× PNG 与已存候选 `827fd93a701de75ebb9b1f30c9e553b80eb62e3bef09482a9917e5fe201d354d` 逐字节一致。画板保留三层原生可编辑文字。 [付费方向板](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png) · [历史统一左线试排](https://github.com/ganjmeng/ComfyArt/tree/be92db9d/qa/1118-linkedin-c-viewport-grid-cab4557f)

![Lovart 历史终稿与原生试排的 x252、320px 与 390px 模拟裁切](linkedin-c-x252-comparison.jpg)

共享 `view_canvas` 从画板本地 x=0 与 x=252 分别读取 1332×396，`max_px` 实下为 1332×396、320×95、390×116。两个 1× 裁片与完整交付 PNG 直接裁切的 RGBA 像素全等，四张较小 PNG 与 Chromium 的独立等比缩放 RGBA 全等。重开后六份 MCP PNG 均逐字节一致。两轮预览前后，画布记录、交付元数据和上传计数均无变化。新项目只上传一次本机历史源，显式导出产生一次本机交付，不产生供应商询价、上传、提交或新增支出。 [运行回执](receipt.json) · [Chromium 测试](browser.xml) · [画布重开截图](linkedin-reopened-canvas.jpg)

![固定视窗头像遮挡模拟](linkedin-avatar-reservation-simulation.jpg)

x=252 测固定在视窗的头像保留矩形，x=0 测职位行的最窄右边距。灰矩形来自同一未遮盖的原始 MCP 裁片上的独立诊断，坐标为裁后的 `[1,150,485,395)`，不写回画布或原 PNG。已冻结的 253 个位置全保全字，历史 x=252 手机量测中 320／390 职位墨高 8／11px，姓名 10／13px。本轮仅验证裁切结果，未测 LinkedIn 实际版面、头像行为或线上展示。 [最左裁切对照](linkedin-c-x0-comparison.jpg)

Lovart 左栏使用实交历史 C JPEG 4128×1024（`09864ada…`）。为在同一模拟层比较，左栏仅展示中裁 16px/边再等比缩到 1584×396 的派生缩图，右栏展示实际共享 MCP PNG。左侧历史已选 C，右侧本机独立试排仍未选并保留交付 HOLD。右侧 320px 职位行仍偏小，本轮不扩大审美签收。 [Lovart 历史成品](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/linkedin-banner/final-original.jpeg)

## 复跑

需保持候选代码和 dist 精确匹配、Chromium、Playwright、编译器、Pillow 及 DejaVu Sans。已付原件与 Lovart 原件从已冻结档案读取，避免重复打包。运行器使用隔离临时 HOME、本机随机端口和共用回环网络夹具。

```bash
bash fixture/run.sh /path/to/clean/ComfyArt /tmp/linkedin-c-proof \
  /path/to/review-assets ./inputs
sha256sum -c SHA256SUMS
```

默认使用既有工作区的测试 Python，也可用 `LINKEDIN_TEST_PYTHON`、`LINKEDIN_TEST_PYTHONPATH` 和 `LINKEDIN_CHROMIUM` 指向环境依赖。该回放不替代 #78 的共享工具 Gate 和角色签收。
