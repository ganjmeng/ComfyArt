# #1118 Alex Chen C 试排的视窗头像避让

在同一实付板纹理和已归档的 C 试排上，把双行价值主张与姓名各向右移 219 px。使用共享 `update_shapes` 只编辑两处 x，三处文字保持原生可编辑。固定于手机视窗的保守头像矩形下，保住全部墨迹的裁切位置由 **50／253** 增至 **253／253**，最右位的遮挡由 7,256 个源图墨迹像素降为 0。左右两图用同一 1332 px 裁切、同一灰色模拟区域。 [旧位置的像素审计](https://github.com/ganjmeng/ComfyArt/tree/97dfadde6e4b8f423c3e57ac546e262581039958/qa/1118-linkedin-viewport-avatar-audit) · [Draft #1118](https://github.com/ganjmeng/ComfyArt/pull/1118)

| 320 px 模拟 | 390 px 模拟 |
| --- | --- |
| ![320 px 同一最坏裁切位置的前后对比](viewport-320-before-after.jpg) | ![390 px 同一最坏裁切位置的前后对比](viewport-390-before-after.jpg) |

原截图在本机 Chromium 项目重开后取得。右侧选中原生画板仍为 1584×396，左侧是真实付费方向板。两轮从同一原件重建，撤回复得旧 PNG，再应用复得候选 PNG。项目重开后实际点击 1× 下载，两轮都得到 `ffc0ab18e6d6472b6802fe0e9324c998ea6348c2dd50efbe5badcef8a5359cb1`。两轮仅变化 21,869 个像素，全部落在双行价值与姓名移动前后的六个墨迹包围框，框外差异为零。付费图、纹理层、渐变、职位、装饰线和原画板对象均用状态及字节断言保护。

![在真实本机 Chromium 重开的原生画板和左侧原始实付方向板](reopened-direction-c-artboard.jpg)

**视觉与交付仍 HOLD。** 桌面中职位行和下方文字分成两个左对齐列，原有的短装饰线显得孤立。320 px 下的姓名墨迹源尺寸折算约 6.73 px，观看时偏小。阈值 16 的缩放差分将抗锯齿边缘计入后，320／390 时姓名高度为 9／10 px，职位与价值主张每行 10／12 px。这些读数描述同源图的压力试验，实际 LinkedIn 几何、设备可读性和上线签收仍待验证。Lovart 的历史图已选择 C，这里的右侧 C 是独立比较稿，真实方向未选。此次无外部供应商请求、新报价、新任务或费用。 [视觉回执](review-receipt.json) · [第一次原生回执](native-01/receipt.json) · [第二次原生回执](native-02/receipt.json)

## 原件与复跑

- 右实付首板原件是 2048×1536 PNG，SHA-256 `f1095f429fe8cb6c50491c74c309b4c79dc2cc3a1be609391caeb77b129e5c73`。纹理来自同一原件半开裁切 `[715,1046,1115,1334)`。 [实付原件](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png)
- 右侧对照试排起点是 1584×396 原生导出，SHA-256 `69d73c81a79343f196b49985181d26d0452d68546c11b557eaed7471026a4314`。 [原生历史试排记录](https://github.com/ganjmeng/ComfyArt/blob/92168382c3876597dc7e890ad87fa976b25be285/qa/1118-linkedin-c-mobile-offset-cab4557f/README.md)
- 左侧 Lovart 已选 C 真终稿为 4128×1024 JPEG，SHA-256 `09864ada95a068f99f078902960033a1b975f8b9e68d0c9d6c7d2f8b0c4fc6bb`。 [左真终稿](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/linkedin-banner/final-original.jpeg)

使用现有精确应用检出 `cab4557fec223042f625e2ec28fa5f4b2fe2d815`，tree `83f6015edc36081c3ca34f221c6553316a8434b0`，dist `bfb5aa1fd3ef4ba5900bf351c91148741928fe20`。依赖已有 Chromium、pytest、Playwright、Pillow 和本机编译器。启动器以独立临时 HOME 运行，网络限本机回环。

```bash
archive=/workspace/scratch/comfyart-911-frozen-evidence
repo=/workspace/scratch/comfyart-1092-gate-browser-compat/exact/ComfyArt
ALEX_PAID_ORIGINAL="$archive/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png" \
ALEX_LOVART_ARCHIVE="$archive/911/lovart-ai/linkedin-banner" \
  bash fixture/run.sh /tmp/alex-c-viewport-new "$repo"
sha256sum -c SHA256SUMS
```
