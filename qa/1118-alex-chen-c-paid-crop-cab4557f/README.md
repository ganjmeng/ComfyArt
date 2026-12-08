# #1118 Alex Chen 方向 C 的实付原件裁切边界

**方向板仍为 HOLD。** ComfyArt 方向 C 原图能裁掉未经请求的人像，也能保留两行现有栅格文案。在现有手机居中裁切和头像保留区同时生效的情况下，原图的整数 4:1 纯裁切无解。此次画板只验证原图的可恢复范围。右侧真实方向仍未选择，终稿未生成。两侧使用同一冻结简报，问卡 A / A / A，零参考。 [简报 #1116](https://github.com/ganjmeng/ComfyArt/issues/1116) · [付费流程 #1118](https://github.com/ganjmeng/ComfyArt/pull/1118)

![同阶段双方实付原图，以及独立原生试裁和手机压力图](paid-c-source-and-native-crop.jpg)

| 在实付 C 方向内逐个检查的整数 4:1 裁切 | 数量 |
| --- | ---: |
| 两行原栅格文案均完整 | 1,288,938 |
| 同时完整去掉右上角人像 | 74,630 |
| 同时通过现有居中手机视窗 | 83 |
| 同时避开现有试排采用的模拟头像圆形 | 83 |
| 同时让头像矩形保留区没有文字墨迹 | 0 |

以原件中的 `[1066,1154,1882,1358)` 为边距最大的保守裁切，取原板 C 水平方向 44.5%，按原生编辑器等比导出 1584×396。放到 320 px 居中裁切预览后，最近的文字与画面边缘约 3.31 px，矩形保留区中仍有 182 个原件上的近白文字核心像素。较小的模拟圆形没有盖住字，实际 LinkedIn 线上设备渲染仍待测。即使只保护字芯并把拟合的人像矩形向内缩两像素，552 个可通过手机居中裁切的候选仍全部未通过矩形留位条件。裁切原画也丢失了左侧蓝色点阵。 [机器回执](crop-results.json)

## 来源与量测

两侧均取方向待选时的 2048×1536 真实图。Lovart 方向 C 首板保留左下轮廓占位，三项文案分开排版，蓝色波带和点阵向右延伸。ComfyArt 实付首板把头照合入右上角，并把姓名和职位放在同一行。对排除外框和阴影的可见内区测量，左右方向 C 条带约为 4.323:1 和 5.585:1。 [Lovart 真首板](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/linkedin-banner/result-original.png)

- Lovart 真首板 SHA-256 为 `78faeb4bb001ec53ae618367b5c134ddf27dc2206533fe730091fb7551a48f01`。
- ComfyArt 实付原件 SHA-256 为 `f1095f429fe8cb6c50491c74c309b4c79dc2cc3a1be609391caeb77b129e5c73`。原实付任务 `87b503af…`，US$0.03，原生画布与原图同 SHA。此轮复核未请求供应商或新报价，费用 US$0。 [ComfyArt 真首板](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png) · [实付回执](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/receipt.json)
- 人像和文案包围框由原尺寸像素目视取值。字芯基于文案框内 `min(R,G,B) >= 135` 和 `max(R,G,B)-min(R,G,B) <= 65`。采用现有压力测试的 1584×396 坐标、居中 `[126,1458)` 和头像矩形 `[1,150,485,395)`。这些边界属于该案模拟预览。

## 原生浏览器回放

两次独立 Chromium 回放通过。`create_frame` 和 `place_image` 使用原件形状的同一素材。既保留原画，也把试裁保存在单一原生图片层中。保存后在新标签重开，源图字节相同，实际 1× 下载与初次导出逐字节相同。两次 PNG SHA-256 均为 `fd3049e824f95c0e7faac811e33f882e06bb50772c1e28a41f78780e0367dbcc`。 [真实付费阶段卡停点](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/native-unselected.png) · [本次原生重开截图](native-06/reopened-native-crop.jpg) · [机器回执](native-06/native-receipt.json) · [第二次回执](native-07/native-receipt.json)

## 复跑

使用现有只读归档根目录、干净的 `cab4557f` 应用检出与对应前端产物。脚本只访问本机回环，依赖与既有 C 案回放相同。可用 `ALEX_PYTHON`、`ALEX_TEST_PYTHONPATH` 与 `ALEX_CHROMIUM` 指定已有依赖。

```bash
archive=/path/to/local/archive
paid="$archive/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png"
left="$archive/911/lovart-ai/linkedin-banner"
output=/tmp/qa-alex-c-crop-replay
python3 -B crop_audit.py "$paid" "$left/result-original.png" > /tmp/qa-alex-c-crop-counts.json
cmp crop-results.json /tmp/qa-alex-c-crop-counts.json
ALEX_PAID_ORIGINAL="$paid" ALEX_LOVART_ARCHIVE="$left" \
  bash run.sh "$output" /path/to/cab4557f/ComfyArt
python3 -B paint_compare.py "$paid" "$left/result-original.png" crop-results.json \
  "$output/native-crop-1584x396.png" /tmp/qa-alex-c-crop-review.jpg
```
