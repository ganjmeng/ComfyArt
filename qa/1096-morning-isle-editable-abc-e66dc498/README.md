# #23 晨屿咖啡三方向板的原生可编辑复验

冻结实答 A/C/A 为官网首页 21:9、仅品牌名字文、按钮「立即尝鲜」。本次审的是选方向前的 A/B/C 三案静态方向板。Lovart 实付 15 积分留下 1344×2016 原件和方向卡。ComfyArt 三处修补均来自第二次实付方向板 `c51e2ce9…` 和期内同案的供应商裁片。保留原板和原任务，融合与合板仅在本机完成。 [冻结简报与答项](https://github.com/ganjmeng/ComfyArt/issues/1095) · [Lovart 原件与停点](../../911/banner-design-director/lovart/07-turn2-canvas-overview.png) · [实付底板](../1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png)

![同一冻结简报下的 Lovart 原始方向板和 ComfyArt 项目重开的三方向板](lovart-vs-reopened-abc.jpg)

本次三向瓶标视觉复核通过。A 的旧左缘和英文下方浅矩形在 800px 和 2 倍标签对照中消失，纸色向瓶身阴影的过渡连续。B 保留斜贴角度和暖色阴影，C 保留纸边与玻璃折光。三案均保留双语字标，放大未见额外的山海徽记、品名或 330 mL。右侧沿用深蓝手写主标题、粉色柚瓣和紧凑版式，左侧为粗体、淡黄柚片，C 方向有明显暖逆光，右侧 C 保留冷蓝海岸。右侧三款的标题、卖点与 CTA 可读，字文瓶标遵循已确认选项。

| 方向 | 纳入的同源原件 | 干净纸面 P90（通过线 5） | 独立图层的像素边界 x / y / w / h |
| --- | --- | ---: | --- |
| A | 同一已付裁片开启共享「融合边缘」，`011a3ebe…` | 2.79 | 1085 / 369 / 147 / 240 |
| B | 已审通过的原生回贴 `e12730dc…` | 3.35 | 1033 / 1096 / 269 / 282 |
| C | 第二次可见墨修补 `8b08c437…` | 4.79 | 391 / 1898 / 161 / 245 |

早先 C 单瓶裁切 `ed0c7405…` 留有山海标志、品名和容量，边界 P90 27.57，本次继续保留为失败例。旧 A 默认回贴的纸面 P90 为 8.42，启用融合之后采用同 1,187 处采样。三块互不覆盖，批准蒙版并集之外变化 0 像素。 [A 同源开启与默认对照](../shared-masked-paste-harmonization-a1fa648d/README.md) · [B 原生实付回执](../1096-morning-isle-abc-visible-ink-a2f90b66/B/live/live-inpaint-receipt.json) · [C 成功与单瓶失败记录](../1096-morning-isle-c-visible-ink-a2f90b66/README.md)

## 原生画布与严格 1× 验证

在公开 Draft #1208 的 `e66dc498dc1a275dd960cfa4bc2993677a926889` 运行，tree `93015dfb6367e3d2fb1027efd7208b8b61026a19`，dist `947f5b3ea5e47e77514d41e021f3d5747d4454d4`。通过共享画布命令创建同尺寸原生画板，按原底板、A、B、C 顺序放入四个图像层。移动 A 8px，实际保存，恢复后重开。四个图像层仍保持同顺序、原坐标、原像素和原件 SHA。每块瓶标修补可独立移动，画面照片与标题保留原有栅格。

浏览器画布 1× 导出实测 1568×2352。重开前后 PNG 逐字节同 SHA-256 `da51224db2db5031a4f609e4f6cea9d99799f4690a2290942cdd195734e19302`，与同源组合的 RGB 逐像素一致。Chromium 1/1。四次回环文件导入，外部供应商报价、提交、费用均为零。画布快照引用本机资产，使用下述夹具可从已归档原件重建快照和图层。 [已重开画布](native-reopened-board.jpg) · [结构化回执](native-editable-board-receipt.json) · [测试回执](chromium.xml)

#1096 的正式验收、21:9 单向终稿及跨端裁切另有各自阶段。两侧本次对照都停在选择方向之前。 [方向阶段](../1096-morning-isle-board-and-replay/README.md) · [Draft #1096](https://github.com/ganjmeng/ComfyArt/pull/1096) · [共享 Draft #1208](https://github.com/ganjmeng/ComfyArt/pull/1208)

## 重跑

将测试复制到独立 ComfyArt 检出的 `tests/`，用同版本已构建 dist、Python 测试依赖、系统 Chromium 与 `cc`。`BOARD_ARCHIVE_ROOT` 指向已检出的 review-assets 工作树根目录。脚本清空环境并限制网络到回环。可用 `BOARD_QA_PYTHON` 和 `BOARD_TEST_PYTHONPATH` 选择本机环境。

```bash
cp fixture/test_morning_isle_native_board.py /path/to/ComfyArt/tests/
BOARD_ARCHIVE_ROOT=/path/to/review-assets \
  BOARD_LOOPBACK_C="$PWD/fixture/loopback.c" \
  bash fixture/run.sh /path/to/ComfyArt /tmp/morning-isle-abc-replay \
  tests/test_morning_isle_native_board.py
```
