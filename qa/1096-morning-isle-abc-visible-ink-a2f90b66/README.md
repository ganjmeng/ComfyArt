# #23 晨屿咖啡 A/B/C 瓶标真实重绘与原生回放

底图为 a2f90b66 第二张实付方向板。A/B/C 分开使用原生蒙版，分别只上传一次裁切并启动一个 Sunburst Edit 1K 1:1 任务。三次报价、Usage 和账单逐项均为 US$0.0585。晨屿两张实付方向板与历次五个瓶标修补任务累计 US$0.5895，本轮 A/B 为 US$0.117。

![Lovart 同范围冻结原图与 ComfyArt 原生合成复跑](review/morning-isle-comparison.jpg)

![原瓶标与三次局部修补原生回贴，等比例原像素裁切](review/label-crops.jpg)

| 方向 | 独立审图 | 干净纸面边界亮度差 P90 | 蒙版内变化像素 |
| --- | --- | ---: | ---: |
| A | 额外印墨已去除，放大可见左缘与英文下方浅接缝，暂缓 | 8.42 | 35,301 |
| B | 保留斜纸标和暖色阴影，纸面连续，通过 | 3.35 | 42,994 |
| C | 保留纸边及光影，纸面连续，通过 | 4.79 | 39,091 |

审图范围为首阶段三向方向板。三处均保留双语字标、瓶身和横幅文案，移除额外徽记、品名和 330 mL。纸面边界采用相同采样规则，复核线为 5 灰阶，并以原像素放大核对接缝。整板待 A 修补通过。续图 21:9 需选择方向后单独验收。

[A 实付原件与回执](A/live/live-inpaint-receipt.json) · [B 实付原件与回执](B/live/live-inpaint-receipt.json) · [C 实付原件与回执](../1096-morning-isle-c-visible-ink-a2f90b66/README.md) · [最初方向板](../1096-morning-isle-paid-structured-a2f90b66/README.md)

## 回测

A、B、C 原生 Chromium 回测分别验明供应商原裁切、浏览器蒙版、裁切坐标、回贴 PNG 与实付结果逐字节一致。三案均为 1568×2352，选区外零像素变化。整板回放在同一底图上依次用原生合成器回贴三份已付原件，自动核对原始裁切字节、原生单案散列、各区域互斥及蒙版并集外零差异，新增供应商调用及费用为零。整板图保留目前 A 的可见接缝。

[A 回测](A/replay/exact-replay-evidence.json) · [B 回测](B/replay/exact-replay-evidence.json) · [C 回测](../1096-morning-isle-c-visible-ink-a2f90b66/replay/successful-c-replay-evidence.json) · [整板 PNG](replay/native-paste-merged.png) · [回放回执](replay/replay-receipt.json)

整板回放需干净的固定 ComfyArt 检出和已安装依赖。用该环境运行 `GATE=1 PYTHONPATH="$repo/tests:$repo/.." python replay_disjoint_patches.py "$repo" ../1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png manifest.json "$fresh_output"`。原件、蒙版、原生回执与供应商价格均保留为独立文件。

## A 案局部颜色融合原型

复用 A 实付裁切、原底图和原蒙版，以蒙版外纸色为边界校正裁片色差。原像素、800px 和 2× 复核均通过，纸面 P90 由 8.42 降至 2.79，34,473 个变化像素均在蒙版内，9,765 个检测到的旧墨像素保持完整重绘覆盖。费用为零。原生实付回贴记录仍保留为接缝失败样本；共享重绘接入待验。 [原型、反例与复跑](local-harmonization/REPORT.md)

![A 付费原生回贴与本地颜色融合，含 2 倍瓶标](local-harmonization/harmonize-01/review-panel-and-2x.jpg)
