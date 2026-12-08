# THREAD & WOOL · 同源书封构图复验

在同一张 1024×1024 实付布艺照片上，对照整图居中裁切和只放大书封。新增原生图层来自原件的书封与窄木桌边缘，边缘羽化用于过渡，同一照片的织物和刺绣保持可查。书封约放大 1.16 倍，向左让出工具位置。底图保留完整，移除叠层即可恢复原有构图。

![左为实付原件，中为真实原生裁切反例，右为同源原生局部放大](fabric-cover-native-comparison.jpg)

| 画面 | 书封近似外接面积 | 道具结果 |
| --- | --- | --- |
| 实付 PNG | 44.75% | 线轴与线保留，剪刀尖已出画 |
| 原生 884 px 居中裁切 | 60.05% | 线轴顶部与更多剪刀出画 |
| 同源原生局部放大 | 59.93% | 右侧 200×1024 px 区域逐像素保留，剪刀尖维持实付原状态 |

面积来自同一张实付原件中手工标定的书封外接矩形，按原生放置坐标换算。它描述构图占比，纹理蒙版面积另待确认。牛仔、灯芯绒、针织、粗织布、格纹、可见针脚和「THREAD & WOOL」均能辨认。书封向左约 43 px，右侧道具形成平衡；放大后在原尺寸可见少量木纹衔接痕迹。剪刀尖超出源图右边，没有可沿用像素。这一派生解决书封比例与保留已见道具的冲突。剪刀完整性、Lovart 同案原件和整套签收继续 HOLD。

![重开后的 ComfyArt 原生画板](native-local-reopened.jpg)

## 原件与复验

实付 PNG SHA-256 为 `a4451877cd88dfa9bef0930cc455d08d42ff8d32bab6af59e8e57118c0dc3085`。右侧校核区为 `[824,0,1024,1024)`，像素变化为零。书封及木纹局部的变化外接范围为 `[109,39,820,980)`。同一 1024×1024 的 1× 新 PNG 在两个 Chromium 原生运行与重开时均得到 SHA-256 `67aedd8c35eec2f7bf497f1e310e350cf50c0177f26a505087d8268c991dd0a1`。输入与派生的放置和导出使用已有共享画布工具。供应商报价、提交、外部请求和新增费用均为零。

[机器回执](receipt.json) · [双跑 SHA](repeat-sha.json) · [第一次 Chromium](chromium-02.xml) · [第二次 Chromium](chromium-03.xml) · [冻结简报](https://github.com/ganjmeng/ComfyArt/tree/949eb135fd6818bf07f81aa0b8223f306c5afbf7/qa/911-identity-case-inputs/fabric-collage) · [实付原件](https://github.com/ganjmeng/ComfyArt/blob/8e51fe02daa46b297e3370e23a99702326245fc7/qa/911-identity-case-inputs/fabric-collage/paid/raw/supplier-original.png) · [#1215](https://github.com/ganjmeng/ComfyArt/issues/1215)

使用干净共享工具构建 `cab4557fec223042f625e2ec28fa5f4b2fe2d815` 和本机 Chromium。运行结果目录包含完整新 PNG、居中裁切缩览、重开的画板与 SHA 回执。本归档用于低体积视觉复核。

```bash
NATIVE_QA_PYTHON=/workspace/.comfyart-test/bin/python \
NATIVE_QA_PYTHONPATH=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages \
bash fixture/run.sh /path/to/ComfyArt /path/to/supplier-original.png /tmp/new-fabric-book-run
```
