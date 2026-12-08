# 星穹剑姬横幅 · 可撤回的左下环境泛光

复用已通过重开核验的 `2048×1152` ComfyArt 原生横幅和两张实付源 PNG。在左下添加两层可独立编辑、移除的径向渐变，形成紫色环境反射。剑沿透明锚点原有角度向左下，尖端仍出画。完整剑身、持剑动作、斜掠剑光和圣殿纵深继续 HOLD。

![同一个原生画板在两版 400 px 缩览中的前后对照](baseline-vs-glow-400px.jpg)

| 取样 | 原排版 → 泛光 |
| --- | --- |
| 左下引导区，1× PNG 的 Y′ P90 | 28.44 → 94.01 |
| 左下引导区，400 px 缩览的 Y′ P90 | 28.37 → 94.01 |
| 文案暗底，400 px 缩览的 Y′ P90 | 18.37 → 18.37 |
| 原生像素变化框，右下边界不计 | `[77,766,892,1117]`，合计 220,905 像素 |

取样沿用几何审计的左下 ROI `[175,780,860,1076]` 和文字背底 ROI `[105,305,810,350]`。Y′ 为伽马编码 8 位 RGB 的 Rec.709 加权亮度。文字、头发、角色和现有剑刃区域像素均保持一致，既有形状以及两张源 PNG 的字节经过复核。

![重开后的原生画布及 2048×1152 画板](native-glow-reopened.jpg)

两次独立离线 Chromium 均 1/1，提供的基线快照已复跑。画板重开后原生 1× PNG 的 SHA-256 为 `ced306c4e153832149206d84a97c38581a5570072c67333016c136d16d97e107`，与初次导出及独立复跑均逐字节一致。删掉两层泛光再导出，逐字节恢复基线 `9b0294f5a15f24cc53d3b3ae3ba9bb9a0a04bb8238daf02956446573751f2b88`。本次供应商报价、任务、外部请求和新增费用均为零。 [机器读数和文件 SHA](evidence.json) · [首次 Chromium 回执](browser.xml) · [复跑](browser-replay.xml) · [原生布局参数](case.json)

## 本机回放

以干净的 `cab4557f` checkout、既有 `native-03/project-snapshot.json` （公开包里为 `fixture/baseline-project.json`）与两张原件运行。运行环境只允许回环访问，脚本核验基线，图层保存，重开与删除还原。

```bash
bash run.sh /path/to/pinned/ComfyArt \
  fixture/baseline-project.json \
  /path/to/qa/1122-xingqiong-real-alpha-3052e0ff/supplier-original.png \
  /path/to/qa/1122-real-hidream-splash-8a63b236/supplier-original.png \
  /tmp/xingqiong-glow-replay
```

可用 `BANNER_QA_PYTHON`、`BANNER_QA_PYTHONPATH` 与 `BANNER_QA_CHROMIUM` 指定既有环境。完整衍生 PNG 和保存快照在本机 `run-03`，当前目录保存小预览、回执和回放脚本。
