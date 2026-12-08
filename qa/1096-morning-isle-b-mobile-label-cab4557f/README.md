# #1096 晨屿咖啡 B 案 · 手机瓶标可读性

沿用官网首页 21:9、仅品牌文字标及 CTA「立即尝鲜」的真实 A / C / A 答项。上排为双方的实付方向 B，Lovart 居中叙事且水面的逆光更强，ComfyArt 将瓶放在右侧。正式会话均停在选方向前。下排是本机的两种 4:5 排版，使用同一已付 ComfyArt 方向板及其既有瓶标修复。B 仍未选，正式两侧 21:9 终稿和质量签收保持 HOLD。 [#1096](https://github.com/ganjmeng/ComfyArt/issues/1096)

![上排为 Lovart 和 ComfyArt 同阶段实付 B，下排为手机原生试排](b-label-before-and-after.jpg)

手机方案把副标与按钮排在同一行。照片宽度增加 28.57%，仍等比使用原有 `[848,796,1568,1540)` 裁片，保留整瓶、两瓣柚子在原裁片内的可见范围及五个可编辑文字层。在 320 px 模拟缩览里，主标由 33 降到 29 px、副标由 16 降到 15 px，CTA 由 15 降到 14 px。原生照片区域未被文字覆盖。瓶标上的英文放大后仍偏小，页眉同一行英文字样仍约 9 px。瓶标的量测是暗蓝字芯沿斜排法向的 P05–P95 范围，定位和色值范围见回执。这里为实际 PNG 的等比例手机缩览，网站前端另验。

| 手机缩览 | 既有照片宽度 | 试排照片宽度 | 瓶标中文 P05–P95 | 瓶标英文 P05–P95 |
| --- | ---: | ---: | ---: | ---: |
| 320 px | 210 px | 270 px | 7.25→9.02 px | 2.28→3.93 px |
| 390 px | 256 px | 329 px | 8.76→11.91 px | 3.47→5.04 px |

两次独立 Chromium 回放通过。手机 640×800 两次实际原生 1× 下载同 SHA-256 `556c152a39ce71d22ba1800be7b72ce79d790db3eb2889fe1fc712fd5da4339d`，桌面宽幅仍逐字节相同于历史 `6239e43a…`。从画布重读引用素材仍为 `da51224d…`，撤回排版只需恢复另存的既有手机稿。原始两张方向板和旧手机稿各自可取。无新报价、供应商提交或新增费用。 [首次回执](native-01/native-receipt.json) · [第二次回执](native-02/native-receipt.json) · [字芯测量](label-measurements.json)

![ComfyArt 重开项目后的宽屏与手机画板](reopened-native-artboards.jpg)

## 原件和复跑

- Lovart 原始实付方向板 `43a16eb6…` 为 1344×2016。 [Lovart 原件](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/originals/turn2-01.png)
- ComfyArt 原始实付方向板 `c51e2ce9…` 为 1568×2352，供同阶段对照。 [实付原件](https://github.com/ganjmeng/ComfyArt/blob/05b1ffd6d6f64ee0e43938a5b4962db707e84fa6/qa/1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png)
- 手机与宽屏回放使用 1568×2352 已修瓶标的同一原生导出 `da51224d…`。公开原始供应商图与三个瓶标原生修复文件可按 #1208 的夹具重建此 PNG。上轮的原生手机基线为 `f692a0de…`。 [瓶标合板回放与素材清单](https://github.com/ganjmeng/ComfyArt/tree/e28f1dd00ae3cbe355fd6e8adb1939f870a325ea/qa/1096-morning-isle-editable-abc-e66dc498) · [旧手机稿及捕获](https://github.com/ganjmeng/ComfyArt/tree/87fee8927d2c302eeaa8c4bb56abb393cf517b8c/qa/1096-morning-isle-b-native-breakpoints)

如本机尚无 `da51224d…`，先在 `e66dc498` 的应用检出中按已公开的合板夹具重建。同阶段原件及其三个已修瓶标输入取 `e28f1dd` 的完整 review-assets 检出。可用 `BOARD_QA_PYTHON` 与 `BOARD_TEST_PYTHONPATH` 选择相同 Python 环境。合板与下方 `cab4557f` 的手机回放分别执行。本轮已独立重建，和历史原生方向板字节一致。 [原件重建回执](source-rebuild.json)

```bash
archive=/path/to/review-assets/e28f1dd
fixture="$archive/qa/1096-morning-isle-editable-abc-e66dc498/fixture"
BOARD_ARCHIVE_ROOT="$archive" BOARD_LOOPBACK_C="$fixture/loopback.c" \
  bash "$fixture/run.sh" /path/to/e66dc498/ComfyArt /tmp/morning-isle-b-source \
  -p conftest "$fixture/test_morning_isle_native_board.py"
sha256sum /tmp/morning-isle-b-source/morning-isle-native-1x.png
```

使用 `cab4557f` 应用及对应的内置 dist `bfb5aa1f`，以及系统 Chromium、编译器和 Python 项目测试依赖。可用 `MORNING_PYTHON` 与 `MORNING_EXTRA_PYTHONPATH` 选择已有环境。回放进程只允许本机回环。

```bash
left=/records/lovart/turn2-01.png
right=/records/right/paid/supplier-original.png
source=/tmp/morning-isle-b-source/morning-isle-native-1x.png
baseline=/records/right/morning-isle-b-mobile.png
output=/tmp/morning-isle-b-label-replay
bash run.sh /path/to/ComfyArt "$output" "$left" "$source" \
  cab4557fec223042f625e2ec28fa5f4b2fe2d815
python3 -B measure_label.py "$left" "$right" "$source" "$baseline" \
  "$output/morning-isle-b-mobile.png" layout.json /tmp/morning-isle-b-label.jpg \
  > /tmp/morning-isle-b-label.json
cmp label-measurements.json /tmp/morning-isle-b-label.json
```
