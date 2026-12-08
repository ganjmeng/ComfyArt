# #1122 星穹剑姬原生横幅局部验证

这次在已有 2048×1152 全身横幅的左下加三条可编辑贝塞尔反光层。反光斜向画面中心，在 400px 宽度仍有前景层次。选用透明度较低的第二稿，光线在原剑前渐隐并留出间隔。横幅复用两张实付真源，保留右侧全身、原剑和剑尖，以及两行可编辑金字。供应商请求、报价、新任务和费用均为 0。

![Lovart 同阶段真图、ComfyArt 原生全身基线、三层反光稿的 400px 对照](lovart-baseline-floor-reflections-400px.jpg)

![ComfyArt 原生画布重开并选中 2048×1152 横幅](native-floor-reopened.jpg)

![原始 1× 导出像素变化区域及保护边界](protected-fields-pixel-difference.png)

| 400px 图像同坐标测项 | Lovart 历史实付横幅 | ComfyArt 全身基线 | 原生反光稿 |
| --- | --- | --- | --- |
| 左下 Y′ P50 / P90 | 108.56 / 212.59 | 19.44 / 28.37 | 21.51 / 52.58 |
| 文字衬底 Y′ P50 / P90 | 42.78 / 67.82 | 15.83 / 18.37 | 15.83 / 18.37 |

1× 图像有 69,193 像素改变，包围框为 `[67,798,1084,1137]`。文字、整个可见角色、剑尖探针及 x≥1100 各有 0 像素改变。剑尖保存在 `(1152.96,1003.84)`，离底边 148.16px。Chromium 重开项目、原生 1× 下载与首次导出同字节，SHA-256 `1b115c985537d5ac5368ff4f3d37110f15b1b62183fd91f976904fa7e4b724d6`。移除三层后导出还原基线 SHA-256 `4e88894f45b5478e83dfa50cc3cc6c8b1affd6fbe920d334d1be25d2e832388a`。回放 1/1 通过。

**HOLD。** 当前真源是持剑站姿。Lovart 历史横幅展示回身挥剑、飘动发丝与圣殿远近层次。三项仍有明显差距，派生图只覆盖背景构图的局部改进。首稿左下 P90 为 84.29，较强的紫光会和角色争夺注意，已保存在本机 `floor-reflection-study/run-01`。

## 回放

`run.sh` 需要固定的 ComfyArt 检出、离线浏览器测试依赖、存档全身原生项目快照、两张实付 PNG 和一个全新的输出目录。`case.json` 固定提交、树、构建、实付图哈希、三个原生图层和审查边界。这个小包保留真图对照、截图、像素图、测试与回执。全幅 PNG、重开项目快照和供应商原件仍在回放本机。

```bash
base=/workspace/scratch/comfyart-1122-native-banner
archive=/workspace/scratch/comfyart-911-frozen-evidence/qa
repo=/workspace/scratch/comfyart-1092-gate-browser-compat/exact/ComfyArt
BANNER_QA_PYTHON=/workspace/.comfyart-test/bin/python \
BANNER_QA_PYTHONPATH=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages \
bash run.sh "$repo" "$base/whole-character-study/public-preview/fixture/project-snapshot.json" \
  "$archive/1122-xingqiong-real-alpha-3052e0ff/supplier-original.png" \
  "$archive/1122-real-hidream-splash-8a63b236/supplier-original.png" /workspace/scratch/xingqiong-floor-replay
```

`evidence.json` 记录分区测量和哈希。`lovart-400px-regions.json` 记录 Lovart 原件的同区测量。`browser.xml` 为本次回放结果。进入本目录运行 `sha256sum -c SHA256SUMS` 核对小包文件。
