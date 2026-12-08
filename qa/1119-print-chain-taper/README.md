# 换装印花 · 项链边缘透明度渐变

用已付 ComfyArt 换装原件和此前登记的独立印花层，保留 `1536×2048` 画板、同一印花位置和同一 RGB 像素。在原贴片上，沿两条项链路径把透明度从 4 px 到 21 px 平滑过渡。透明度只降低，仍可在原生画布上替换、移动或删除。供应商原件、原贴片和新贴片各为独立资产。

![Lovart 历史实付原件、原登记贴片与渐变贴片的 100% 原像素裁片](comparison-100pct.png)

| 核对项 | 结果 |
| --- | --- |
| 较亮印墨跨度 | Lovart 223×135 px。ComfyArt 原贴片与渐变贴片均为 218×128 px。范围采用冻结的同一阈值和 1%–99% 坐标跨度。 |
| 项链侧的贴片亮度阶跃 | 扣同一实付底图后，4,837 个相邻像素对的 Rec.709 Y′ 残差阶跃 P90 从 31.773 降至 9.779，P95 从 46.184 降至 14.079。该读数只描述贴片引入的横向变化。 |
| 像素保护 | 8,255 个变动像素均位于渐变遮罩内。两条项链各 ±3 px、四个冻结的衣料取样框和遮罩外均为零差。 |
| 画面验收 | `100%` 裁片可见链边原来的硬断减轻，仍有轻微的过渡影。ComfyArt 的眼睛和人物剪影较 Lovart 软，整体印花锐度与层次继续 HOLD。 |

![重开后的原生可编辑画布](native-reopened.jpg)

离线 Chromium 1/1。重开后从原生导出菜单获得同一 `1536×2048` PNG，SHA-256 为 `0799e630a3c5af053f367a0093c05d068430d3c96a6b4c53c225e1aaf4a5f7ec`。移除渐变层并放回原登记贴片后，导出逐字节恢复 `5756f3db…`。供应商询价、任务和新增费用均为零。 [机器回执](receipt.json) · [Chromium 回执](browser.xml) · [冻结阈值和区域](fixture/case.json)

## 复跑

使用 ComfyArt `cab4557f` 的干净 checkout，三个历史文件依次为 ComfyArt 实付原件、此前登记的独立印花层与 Lovart 实付原件。测试为本机回环。完整 PNG、可重开快照和渐变 RGBA 贴片保留在本机 `native-01`。

```bash
bash fixture/run.sh /path/to/ComfyArt \
  /path/to/qa/1119-clothing-real-ordered-d3400216/supplier-original.png \
  /path/to/qa/1119-native-print-registration/original-garment-print-layer.png \
  /path/to/911/lovart-ai/clothing-swap/result-original.png \
  /path/to/new/output
```

`PRINT_QA_TMP_ROOT` 默认 `/dev/shm`。对于已有工具环境，可用 `PRINT_QA_PYTHON`、`PRINT_QA_EXTRA_PYTHONPATH` 和 `PRINT_QA_CHROMIUM` 指定依赖及浏览器位置。输出目录需要为新路径。 [文件 SHA-256](SHA256SUMS)
