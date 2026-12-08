# #1201 栅格导出候选合并评估

建议推进 #1212，使用本地测试补丁 `ac1b75ccd049c37559d6a82a77e1c9b91540fd23` 作为它的快进提交。该提交只更新两处测试，生产源码和 dist 与 `5bd01750` 一致。#1202 的 PNG/JPG 修复和真实矩阵继续留档，合并安排等待 Product 与 EL 裁定。 [#1201 验收范围](https://github.com/ganjmeng/ComfyArt/issues/1201) · [#1202](https://github.com/ganjmeng/ComfyArt/pull/1202) · [#1212](https://github.com/ganjmeng/ComfyArt/pull/1212)

## 原生 Chromium 实物

三个精确 dist 使用同一 320×240 画板，一处红色图形位于左上，另一处蓝色图形位于右下。浏览器设备像素比为 1。右键项目从真实画布菜单触发，剪贴板文件通过 Chromium 的 Clipboard API 取回。PDF 页面用 Poppler 以 72 dpi 渲染。供应商询价、提交和费用均为零。

| 原生操作 | 主干 `9db92755` | #1202 `873c6342` | #1212 `5bd01750` |
| --- | --- | --- | --- |
| 打开画板导出弹窗，保留默认 PNG 2× | 1280×960 | 640×480 | 640×480 |
| 右键导出为 PNG | 640×480，三份 SHA 相同 | 同左 | 同左 |
| 右键复制为 PNG，再读剪贴板 | 640×480，三份 SHA 相同 | 同左 | 同左 |
| 选择 PDF 1× | 页面与图像字典 320×240，内嵌 JPEG 640×480 | 与主干 PDF 逐字节一致 | 页面、图像字典和内嵌 JPEG 均 320×240 |
| PDF 实际渲染 | 红蓝图形错位，两个取样位置失配 | 与主干渲染逐字节一致 | 两色块恢复到原画板位置，代表色取样与内嵌 JPEG 一致 |

| 主干及 #1202 的实际 PDF 渲染 | #1212 的实际 PDF 渲染 |
| --- | --- |
| ![主干 1× PDF，渲染后红色图形移位，右下蓝色图形丢失](native/main/pdf-render.png) | ![#1212 1× PDF，左上红色图形和右下蓝色图形保持](native/pr1212/pdf-render.png) |

PNG/JPG 的 1×、2×、3× 普通与有样式画板共 12 个旧控制格已由 #1202 在精确头验证。本次沿用该证据，另对默认入口、右键路径与 PDF 做原生复验。#1212 的 PNG/JPG 下载与 #1202 使用同一像素比，测试补丁让双倍默认行为的替身按 tldraw 的真实规则编码，从实际输出断言 PNG/JPG 1×、2×和默认 PNG 2×的尺寸。 [既有 12 格归档](https://github.com/ganjmeng/ComfyArt/blob/0312313e493b0f079410abca7a658babaa04f7c9/qa/1201-raster-scale-native-873c634/README.md) · [三头独立新测记录](matrix.json)

## 测试补丁及发布边界

仅把本地候选的两处测试移植到 #1202 精确头，PDF 1×和 2×均在 JPEG 实际尺寸等于 XObject 声明的断言失败，其余 10 项通过。在本地 #1212 快进候选上，12 项导出测试、2 项原生 Chromium 及 1 项相邻时间线导出测试全部通过。候选 dist 树为 `b38b307c9e6cfc91da575e32d2503667c6a0fed9`，与 #1212 当前远端头一致。 [#1202 测试对照](1202-test-only-red.log) · [候选绿测](1212-followup-green.log)

#1202 有标准 CI 通过；#1212 的官方精确门禁绑定 `5bd01750`，17 项历史失败、零新增、原始退出 1。#1210/#1211/#1212 的支持组合曾以同 dist 通过，历史运行继续绑定原头。新候选仅有本地记录，仍待正式签收及新头门禁。 [#1202 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47774642682/job/146478895427) · [#1212 精确门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47956718118) · [共享组合档案](https://github.com/ganjmeng/ComfyArt/tree/6fd9f389060022c6645ae87f87562f9e76d17aee/qa/1210-1212-combined-exact-gate-47959896505)

本地回放从各精确 worktree 根目录运行 `fixture/run.sh`，传入一个新的输出目录。需要 pytest、Playwright、系统 Chromium 和 Poppler；可用 `RASTER_PYTEST` 选择测试环境，用 `RASTER_TEST_PYTHONPATH` 指向 Playwright 模块。已归档比较可直接执行 `python compare.py`，它核对实际文件摘要、断言尺寸并确认 PDF 构图正常恢复。 [原生夹具](fixture/test_native_export_edges.py) · [摘要校验](SHA256SUMS)

