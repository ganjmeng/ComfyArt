# #37 Alex Chen C 移动避让与统一文字左线

使用原生可编辑图层，在同一张已付方向板纹理上对齐职位、价值主张和姓名。三项保留完整原文。把装饰短线移到整组文字下方，并提高姓名字号。对照为上一张避让试排 `ffc0ab18…` 和本次候选。两张均通过视窗固定保守头像矩形全部 253 个横向裁切位置。 [#1118](https://github.com/ganjmeng/ComfyArt/pull/1118)

| 320 px 模拟裁切 | 390 px 模拟裁切 |
| --- | --- |
| ![320 px 同一最右裁切的旧稿及对齐试排](viewport-320-before-after.jpg) | ![390 px 同一最右裁切的旧稿及对齐试排](viewport-390-before-after.jpg) |

三处文字的实际墨迹左界为 x=752–754。职位保留单行，墨迹最右 x=1300，距最窄裁切右界留 32 个源像素，320 px 约 7.7 px。实际 320 px 缩放后姓名差分墨高由 9 增至 10 px，390 px 由 10 增至 13 px。源图墨迹高度几何投影为 320 px 约 8.41 px，上一版为 6.73 px。实际职位行墨高在 320／390 px 从 10／12 降至 8／11 px。差分以最大通道差 16 计入可见抗锯齿。 [第一次回执](native-01/receipt.json) · [第二次回执](native-02/receipt.json)

![Chromium 重开项目后选中的 1584×396 原生画板](reopened-direction-c-artboard.jpg)

两次 Chromium 运行均从同一已付图及历史试排复建，撤回原生样式和位置恢复旧 PNG，再应用恢复同一新 PNG。新开页面重载已保存的画板，真实点击 1× 下载，两次原生导出的 1584×396 PNG SHA-256 均为 `827fd93a701de75ebb9b1f30c9e553b80eb62e3bef09482a9917e5fe201d354d`。原件、裁片、底色和渐变均通过对象及原字节断言。14,396 个变化像素落在新旧文字及装饰线的局部区域，框外零变化。隐藏文字检查底板时差分仅为新旧短线的 552 像素。

**视觉交付仍 HOLD。** 桌面形成清晰的同一左线，短线与姓名重新成组。320 px 下姓名更易辨，长职位行变小且右缘较紧。实际 LinkedIn 头像、裁切、设备展示与用户选向未验。Lovart 的 C 是历史已选终稿，右侧为独立比较试排。此次没有新报价、生成、供应商请求或费用。 [视觉判定](review-receipt.json)

## 原件与复跑

付费右首板是 2048×1536 PNG，SHA-256 `f1095f429fe8cb6c50491c74c309b4c79dc2cc3a1be609391caeb77b129e5c73`。纹理裁片保持 `[715,1046,1115,1334)`。对照候选起点为 `ffc0ab18e6d6472b6802fe0e9324c998ea6348c2dd50efbe5badcef8a5359cb1`。 [实付原件](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png) · [Lovart 真终稿](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/linkedin-banner/final-original.jpeg)

使用已有精确应用检出 `cab4557fec223042f625e2ec28fa5f4b2fe2d815`，tree `83f6015edc36081c3ca34f221c6553316a8434b0`，dist `bfb5aa1fd3ef4ba5900bf351c91148741928fe20`。夹具用共享原生画布工具创建画板，使用共享 `update_shapes` 移动，非预设字号经原生编辑器文字属性精确设置。启动器隔离临时 HOME 并只允许本机回环。

```bash
archive=/workspace/scratch/comfyart-911-frozen-evidence
repo=/workspace/scratch/comfyart-1092-gate-browser-compat/exact/ComfyArt
ALEX_PAID_ORIGINAL="$archive/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png" \
ALEX_LOVART_ARCHIVE="$archive/911/lovart-ai/linkedin-banner" \
  bash fixture/run.sh /tmp/alex-c-aligned-new "$repo"
sha256sum -c SHA256SUMS
```
