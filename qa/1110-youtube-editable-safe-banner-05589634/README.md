# Loomi Studio 移动安全区可编辑排版

#911 的技能 #29。此稿在 Lovart 历史 A/A 后留下的真实无字底图上，用 ComfyArt 共享画布工具创建 2560 × 1440 Artboard。标题、频道内容与周更说明是三块独立文字。底图使用原件的完整 16:9 画面。Lovart 历史停在无字底图，ComfyArt 已付方向板仍待选。 [双方原件、历史答项与实付阶段](https://github.com/ganjmeng/ComfyArt/pull/1110)

![同一真实底图的旧扁平出图与当前可编辑出图](mobile-crops-side-by-side.png)

| 分享的中央裁片 | 旧 PNG 的三行墨高 | 可编辑稿的三行墨高 |
| --- | --- | --- |
| 320 px | 15 / 8 / 8 px | 19 / 11 / 10 px |
| 390 px | 18 / 10 / 9 px | 23 / 14 / 12 px |

用中央 1546 × 423 源像素窗口和相同下采样测量。右栏相对各自无字底图的所有变更像素均在产品严格安全区内。旧 PNG 副标题有 75 个差分墨迹像素与底图笔触重叠，三条新文字的同阈值重叠均为 0。按每行文字色和底图像素计算，最低对比度为 6.65:1。第一次原生试排放大副标题后出现笔触重叠，调整字号与位置后复测通过。

两次独立 Chromium 回放都真实关闭并重开项目。三块文字保留相同 ID、字词、字号和位置。临时修改周更文案改变 4,411 个像素，全部在周更行范围内。还原后和重开后用工具栏实际下载 1× PNG，均得到同一 SHA。 [第一次回执](native-01/receipt.json) · [第二次回执](native-02/receipt.json) · [原生 2560 × 1440 PNG](native-editable-banner.png)

![重开的 ComfyArt 原生编辑画板和同一归档底图](reopened-native-artboard.jpg)

手机图是固定居中裁切的实测，实际 YouTube 各端发布布局待验。右侧首板 C 的网格、笔触和叶形仍在源原件底边截断，该方向及右侧最终交付保持 HOLD。此次使用已付原件，新增供应商报价、提交和费用均为零。

## 复跑

锁定源码 `0558963430f43eadc8bac13fcac990f26a4c2257`、tree `c289cd4f17c51a9c5180e9adb242b5d8c82774fa`、dist `5a9c87a99c6076abf30d4f0e87a4efc14171216a`。在安装 Chromium、Python 测试依赖、Node 依赖与 C 编译器的检出上运行。归档根目录结构与下面的来源一致，夹具逐件校验原始 SHA。

- [Lovart 方向板与无字底图](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner)
- [ComfyArt 同阶段已付方向板](https://github.com/ganjmeng/ComfyArt/tree/c77cb424b65da6b7e84093b66b141bc5c00a7791/qa/1110-youtube-paid-board-1d06dd0c)
- [旧版原生工具生成的扁平 PNG](https://github.com/ganjmeng/ComfyArt/blob/46e346b24500195fa87443768c62155b0fc8c037/qa/youtube-banner-833169d/lossless-rgb/06-final.png)

```bash
bash fixture/run.sh /path/to/ComfyArt /tmp/youtube-editable-proof /path/to/archive
python -B fixture/compare_mobile.py /tmp/youtube-editable-proof /tmp/mobile-crops.png
sha256sum -c SHA256SUMS
```
