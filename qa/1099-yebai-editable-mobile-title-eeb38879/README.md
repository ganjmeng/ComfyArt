# 野白电台 B · 390px 局部标题复排

以 ComfyArt 实付图的原生竖封 `326fc56e…` 为底，将「城市微徒步 · 下班后的三公里」改为两行可编辑字。390×520 导出实测原标题 18px，新两行 27px 和 26px，准确保留中文和中点。夜蓝天空、品牌、人像、路灯和桥景保留。独立视觉审查认可局部清洁度和移动端可读性，双行前缀与正文权重接近，留给同阶段成片审阅。

![390px 原生导出对比，左原版右局部修订](native/second-native/mobile-390px-before-after.png)

[上轮实付原图与规范化竖封](https://github.com/ganjmeng/ComfyArt/tree/8371df8ddba49eb109d5ea3e0d1e91b0a02f583a/qa/1099-yebai-shared-anchor-eeb38879) · [原尺寸旧字、清理、复排三阶段](native/second-native/native-title-source-clear-edit.png)

## 原生局部编辑

完整原画保留为底层，使用 `place_image` 放置从同图近邻天空构造的透明补片，用共享 `add_text` 建两层可编辑标题。在 1536×2048 的批准矩形 `[128,548,1140,784)` 之外，RGBA 变化像素为零。版内共 114,886 个像素变化，集中在 `[134,554,1135,775)`。实际画布临时把「三」改为「二」，恢复后得到相同原生导出。

原生直调、冷重开后的工具栏 1× 下载和导入外部 ZIP 后经 Composer 导出的 PNG 逐字节一致。文件 SHA-256 为 `4677e12d2526415cd1d58f061e912182188829484c0a40d181bec0417e02678f`。

![实际原生画布和两个标题层](native/second-native/native-editable-artboard.jpg)

[精确成片](native/second-native/right-editable-title-1x.png) · [原生回执](native/second-native/receipt.json) · [冷重开 1×](native/second-native/cold-toolbar-1x.jpg) · [透明补片](native/second-native/title-sky-patch.png)

## 外部 Skill ZIP

浏览器实际导入 `SKILL.md` 和 `layout.json`，从个人技能进入 Composer。固定测试模型通过 `skill` 读取自己安装的附件，用实际 `get_canvas` 定位原图与补片，再走同一套 `create_frame`、`place_image`、`add_text`、`export_artboard` 工具。完成前复查画板当前版本与导出回执相符。复跑只用本机网络，媒体供应商提交和新增费用均为零。

![外部技能经 Composer 导出的实际画布](external/external-title-canvas.jpg)

[导入用 ZIP](external/editable-local-title-qa.zip) · [实际 Composer 工具调用与导出版本](external/receipt.json)

## 复跑

使用精确构建 `eeb3887955d1370b2a067c03f43f5b38f7113c69`、Chromium、Noto Sans CJK SC、现有 ComfyArt Python 测试环境和 Linux `/dev/shm`。以已归档的 `exact-delivery-1536x2048.png` 作输入。

```sh
bash native/run.sh /path/to/ComfyArt eeb3887955d1370b2a067c03f43f5b38f7113c69 \
  /path/to/exact-delivery-1536x2048.png /path/to/new-native-output
bash external/replay.sh /path/to/ComfyArt eeb3887955d1370b2a067c03f43f5b38f7113c69 \
  /path/to/exact-delivery-1536x2048.png /path/to/new-import-output
```

Lovart 原项目方向卡仍待用户确认。本包只记录 ComfyArt 局部复排的验证。
