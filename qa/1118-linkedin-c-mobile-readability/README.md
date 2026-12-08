# #37 LinkedIn · C 案手机首行复验

历史 Lovart 按钮 A 的语义是「方向 C 差异化信号」。此次沿用该方向的历史真终稿作对照，只在独立 ComfyArt 原生比较稿里微调职位行。底纹仍取自右侧已付方向板，三处文案均可编辑。

![左 Lovart 历史 C 案真终稿，右更新后的 ComfyArt 独立原生预览](lovart-c-and-native-preview.jpg)

![两张均为 320 px 的同裁切预览，头像为灰色模拟圆形](mobile-320-before-after.jpg)

| 校核 | 结果 |
| --- | --- |
| 职位行墨迹 | 390 px 预览由 7.03 增至 9.95 px，320 px 由 5.77 增至 8.17 px。先加该案 7.5 px 下限，旧样式定向 1/1 失败，再放大 32→43 并上移 6 个画布像素，定向 1/1 通过。 |
| 修改范围 | 两个原生 PNG 仅 9,134 像素变化，全部落在职位行 `[537,98,1209,132)`。左下头像留位仍是 118,580 个纯色像素，横向模拟裁切仍为 `[126,1458)`。 |
| 原生交付 | 1584×396，三原生文本层，实际修改并恢复一层。重开 1× 下载与首出同 SHA-256 `7bea9ef58f7092ec935342ca4c451f407124ac06f32bb8fc154be6548aabb020`，实付源板仍为 `f1095f42…`。 |
| 验证范围 | 390/320 px 是模拟裁切和头像位置，LinkedIn 线上渲染待验。右侧真实方向卡仍未选择，方向板保持 HOLD。本轮供应商报价、提交、费用均为零，正式成片及签收待验。 |

![重开后的 ComfyArt 编辑画布及精确 1× 导出](reopened-direction-c-artboard.jpg)

## 复跑

使用干净的 `cab4557f` 和其对应前端产物，指定已安装的 Python/Chromium 依赖及两边真档。输入哈希在 `layout.json`。回放进程只允许本机回环。

```sh
ALEX_PAID_ORIGINAL=/path/to/supplier-original.png \
ALEX_LOVART_ARCHIVE=/path/to/lovart/linkedin-banner \
bash run.sh /tmp/alex-c-mobile-qa /path/to/ComfyArt
```

旧样式反例可在独立夹具副本中把第一行 `size` 恢复至 32、`y` 至 95、`max_bottom` 至 140，保留 7.5 px 断言。左档目录须包含选卡截图和真终稿。可用 `ALEX_PYTHON`、`ALEX_TEST_PYTHONPATH` 与 `ALEX_CHROMIUM` 指定现有依赖。 [机器回执](receipt.json) · [Chromium 回执](browser.xml) · [390/320 px 演示](mobile-avatar-stress.jpg)
