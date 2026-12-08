# #39 换装 · 精确 3:4 原生派生与印花保真复核

既有供应商原 PNG `6288ae57…` 为 1664×2224，正式锁定 3:4 与 Lovart 历史原图 1536×2048。以实付原件作独立原生尺寸派生，同源画板保留整个姿势、头发、心形吊坠和背景。 [原实付与同简报回执](../1119-clothing-real-ordered-d3400216/README.md)

![Lovart 历史原件、ComfyArt 历史实付原件及原生精确 3:4 PNG](lovart-paid-native-portrait.jpg)

原生画布使用共享的 create_frame、place_image 与 export_artboard。源像素等比使用中央裁片，顶部与底部各裁约 2.67 源像素，完整保留横向范围。画板仅有一个同源图层；无新增文字、服装编辑或生成。用同一裁片在独立采样器测得全图 RGB 平均绝对差 0.42 个 8-bit 编码值，印花区 0.848，面发区 0.517，项链区 0.678。差异量化覆盖采样舍入。原实付源在重开后重新下载仍同 SHA。

两次独立 Chromium 回放及各次重开 PNG 均逐字节一致，1536×2048 PNG SHA-256 为 `f68575d42c7e3f0d426b2cf85525145f4381fe5151abda3ae46dd248e56b2231`。零报价、供应商任务与新增费用。 [精确原生 PNG](exact-portrait.png) · [原生重开截图](reopened-portrait.jpg) · [机器回执](portrait-receipt.json)

![原始两张成品中高亮印墨的近似范围，黄框为审图标注](print-highlight-comparison.jpg)

同一归一化胸口区域的亮色印墨近似值，Lovart 宽/高占全图 14.52% / 6.59%，ComfyArt 实付原图为 12.92% / 5.26%。右侧相对约窄 11%、矮 20%。这些数据衡量指定色阈值的印墨范围，完整图案面积、真实锐度、衣摆和身份细节仍以肉眼审图和实际任务为准。原实付尺寸差异及胸印质量继续保留 HOLD。 [阈值与敏感度回执](bright-ink-receipt.json)

## 复跑

使用已安装的 Chromium、项目测试依赖及 Python 图像依赖，在干净的 `cab4557f` checkout 保留原提交 dist。仅本机回环。

```sh
bash fixture/run.sh /path/to/ComfyArt /tmp/clothing-exact-portrait \
  /path/to/lovart/clothing-swap /path/to/comfyart-paid-dir \
  cab4557fec223042f625e2ec28fa5f4b2fe2d815
python -B fixture/measure_bright_ink.py /path/to/review-assets
```

第 4 项目录含原付费 `supplier-original.png`。可通过 `CLOTHING_QA_PYTHON` 和 `CLOTHING_QA_EXTRA_PYTHONPATH` 指定已有依赖环境。 [首次浏览器回执](chromium-2.xml) · [复跑回执](chromium-3.xml)
