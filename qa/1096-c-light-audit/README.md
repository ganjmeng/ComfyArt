# #1096 晨屿咖啡方向 C 光影复核

**方向 C 视觉仍为 HOLD。** 两侧取冻结简报和回答 A / C / A 后的真实三方向板。参考板方向 C 的右上有暖色光源，水面有明亮、有颗粒的反射。右侧实付源的方向 C 以冷蓝为主。我在已有可编辑板上试加五个可单独移除的原生径向渐变，限制在方向 C 的右上天空和右侧水面。并排审图中水色回暖，仍能看到明显的冷暖反差，右侧水面细节也略有损失。两侧仍处于待选方向阶段，21:9 终稿另验。 [#1096](https://github.com/ganjmeng/ComfyArt/issues/1096)

![左为 Lovart 实付方向 C，中为 ComfyArt 实付源方向 C，右为原生光影试排](c-light-direction-comparison.jpg)

| 水面取样 | Lovart 方向 C | ComfyArt 基线 | ComfyArt 试排 |
| --- | ---: | ---: | ---: |
| Y′ P90（0–255） | 249.91 | 183.36 | 192.06 |
| R−B P90 | +43 | −99 | −46 |
| Y′ 高于 220 的像素占比 | 39.38% | 0.14% | 0.14% |
| 平均相邻像素亮度差 | 3.220 | 2.819 | 2.423 |

左、右构图各自固定取光源一侧的同类区域。两个右侧样本使用完全相同的坐标，Y′ 以 sRGB 码值按 BT.709 权重计算。亮度峰值提升 8.70，高光面积维持 0.14%，相邻亮度差下降约 14%。这次试排无法从现有冷色底板还原左侧高亮的海面波纹和瓶身暖边光。取样框与数值在 [c-light-metrics.json](c-light-metrics.json)。

## 原生验证

- 两次在独立 Chromium 测试会话重跑并通过。分别耗时 25.32 秒和 25.49 秒。两个会话都将原有四个带哈希的素材层导入真实画布，并生成相同的 1568×2352 PNG。应用版本为 `e66dc498dc1a275dd960cfa4bc2993677a926889`，树 `93015dfb6367e3d2fb1027efd7208b8b61026a19`，内置 dist `947f5b3ea5e47e77514d41e021f3d5747d4454d4`。 [原生画布截图](native-03/native-reopened-warm-c.jpg) · [首次回执](native-03/native-editable-board-receipt.json) · [复跑回执](native-04/native-editable-board-receipt.json)
- 共 75,310 个像素发生变化。A/B 全区、C 瓶体与瓶标、C 文案及允许区外零像素差。保存后新开浏览器标签导出字节相同。删除五个新增层后，导出与历史基线逐字节相同。没有供应商调用、报价或提交，新增费用为 US$0。 [首次 JUnit](native-03/browser.xml) · [复跑 JUnit](native-04/browser.xml)

| 证据 | SHA-256 |
| --- | --- |
| Lovart 实付方向板 PNG | `43a16eb69de0bafd7f24553b6b5eb79cee3b005951e00fd4bdfeee729ef7e035` |
| ComfyArt 实付原件 PNG | `c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781` |
| ComfyArt 历史原生基线 PNG | `da51224db2db5031a4f609e4f6cea9d99799f4690a2290942cdd195734e19302` |
| ComfyArt 本轮原生试排 PNG | `4ec491c014f9a4e17d92de266cac26b018fb89e26dd23bdfa8cea92f05d8320b` |

冻结素材与先前标签修复证据可分别按提交获取。 [Lovart 原件](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/originals/turn2-01.png) · [ComfyArt 实付原件](https://github.com/ganjmeng/ComfyArt/blob/05b1ffd6d6f64ee0e43938a5b4962db707e84fa6/qa/1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png) · [三瓶标历史原生回放](https://github.com/ganjmeng/ComfyArt/tree/e28f1dd00ae3cbe355fd6e8adb1939f870a325ea/qa/1096-morning-isle-editable-abc-e66dc498)

## 本机复跑

固定应用检出及已构建 dist，准备 Chromium、Python 测试依赖、`cc` 和带附件的 `review-assets` 检出目录。脚本清空进程环境，仅允许回环网络，冻结输入校验见 `fixture/pins.json`。需要选择已有 Python 环境时设置 `BOARD_QA_PYTHON` 和 `BOARD_TEST_PYTHONPATH`。

```bash
BOARD_LOOPBACK_C="$PWD/fixture/loopback.c" \
BOARD_ARCHIVE_ROOT=/path/to/review-assets \
bash fixture/run.sh /path/to/ComfyArt /tmp/morning-isle-c-replay \
  "$PWD/fixture/test_morning_isle_native_board.py"
```

用于像素验收的两个完整 PNG 都可由复跑重建。已有历史基线时，也可恢复试排原件。以已冻结的 `morning-isle-native-1x.png` 为基线，下列命令在本次留档时已验证重构字节相同。增量文件只留本机。

```bash
zstd -d --patch-from=morning-isle-native-1x.png direction-c-warm.patch.zst \
  -o morning-isle-c-warm-native-1x.png
sha256sum morning-isle-c-warm-native-1x.png
python3 measure_c_light.py /path/to/lovart/turn2-01.png \
  morning-isle-native-1x.png morning-isle-c-warm-native-1x.png \
  /tmp/morning-isle-c-comparison.jpg > /tmp/morning-isle-c-metrics.json
sha256sum -c SHA256SUMS
```
