# #23 晨屿咖啡原生局部重绘瓶标

以第二张实付方向板 `c51e2ce9` 原件为底图，冻结三处瓶标纸面内的套索。原生 Inpaint 对三个选区合并取一张 1368×2352 裁切，在同一报价单工作流内提交。Sunburst Edit 的供应商价档为 4K、9:16，一个参考裁切。官方价格、Usage 和钱包变化均为 **US$0.1755**，一笔裁切上传和一个生成任务。浏览器蒙版留在本地回贴链路。此前两张板实付 US$0.18，合计 **US$0.3555**。 [原始第二张板](../1096-morning-isle-paid-structured-a2f90b66/README.md) · [官方报价取消回执](preflight/evidence.json) · [真实付费回执](live/live-inpaint-receipt.json)

![Lovart 冻结原板与 ComfyArt 原生瓶标修补板](review/morning-isle-comparison.jpg)

三个瓶标的山海图形、未确认容量和额外文字已清掉。中文、英文字标，三案构图及全部 12 组横幅文案完整。输出 1568×2352，实际蒙版之外变化 **0 像素**。图 A、B、C 在选区内分别变化 35,409、43,168、39,440 像素。 [精确像素审计](live/pixel-invariants.json)

纸面质感保留 **HOLD**。三处均有明暗台阶，A、C 缩小至 800px 全图仍可见浅色边框，B 于放大裁片可见倾斜亮块。独立审图的干净纸面边界亮度差第 90 百分位约为 A 24.3、B 14.6、C 32.5 灰阶。验收范围是未选择方向的同一阶段方向板，正式 21:9 成品及跨端裁切待后续选择。 [完整原生画布](live/03-native-paste.png)

![三处瓶标修补前后原尺寸裁片](review/label-comparison.jpg)

供应商真实裁切结果 2160×3840，SHA-256 `bc465a221435ae4f23490157d73ab96f96adbc2ea655b659f6d149518b717edd`。应用整板输出 `df0070925f0af39fd4eb1c3ed3403fa271ea40a76a0b3f81ec54b3d972f5179b`。用同一裁切原件在 Chromium 零外部费用回放，获得逐字节一致的整板。 [供应商裁切原件](live/supplier-crop-result.png) · [完整回贴原件](live/canvas-paste-final.png) · [原样回放](replay/replay-evidence.json)

同源版本、供应商报价、精确套索和比对脚本可复用。本地模拟用于验一次报价确认、裁切、编辑和回贴流程。付费原件与无外网回放单独留档。 [固定交付参数](fixture/plan.json) · [套索坐标](fixture/selection.json) · [像素检查脚本](fixture/verify_label_pixels.py)

同一实付裁切与原板还做了一次向内羽化的零费原生回放。原蒙版以外零像素变化，边缘减弱，但 800px 全图和三处 2× 裁片仍有色块。保留为独立衍生反例，正式真图仍指向上面的原生实付回贴。 [羽化对照](replay/feather-r2/boards-long-edge-800.jpg) · [衍生回执](replay/feather-r2/replay-evidence.json) · [同一采样点亮度差](replay/reviewer-boundary.json)
