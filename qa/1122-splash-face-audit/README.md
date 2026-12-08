# #1122 · 星穹剑姬竖版开屏面部可读性

同案比较固定 A 星辉圣殿·白金紫、1080×1920 竖版和两行中文。左取历史 Lovart 实付竖版 PNG，右取同案实付 HiDream 及其已核验的 1× 原生画板。右侧新增两层可撤销的局部面部补光。 [Lovart 开屏](https://github.com/ganjmeng/ComfyArt/blob/7f4d6a897846ec62f4e9ca5d675b8b8a728b3477/911/lovart-ai/game-art/originals/turn2-03.png) · [HiDream 真原件与原生基线](https://github.com/ganjmeng/ComfyArt/tree/abf74c8af745ce896c04a3c17102b1352f918d00/qa/1122-real-hidream-splash-8a63b236)

| 指标 | Lovart 同案 | ComfyArt 原生基线 | 原生补光 |
| --- | ---: | ---: | ---: |
| 390 px 宽时的投影眼距 | 19.70 px | 12.72 px | 12.72 px |
| 颊区 Y′ P50 | 214.72 | 203.08 | 205.80 |
| 颊区 Y′ P90 | 227.37 | 211.45 | 215.12 |
| 双眼中点 y，1× | 646 | 870 | 870 |

眼中心和两侧颊区为人工标注，Y′ 按 BT.709 权重读取 sRGB 码值。按右图完整剑身和双靴的外接范围、两行文字下方的可用区域以及 24 px 外边距估算，保持全轮廓的等比放大上限约 1.127×。此时 390 px 下眼距约 14.34 px，达到左图尺度需约 1.549×。左侧开屏本身在底边裁掉部分腿部。现有右图的面部尺度、位置以及周围光效仍然 HOLD。 [可复跑指标](face-metrics.json)

两次真实 Chromium 回放均复原已归档的右侧画板 `1529a2c1…`。两层原生径向填充只改动 `[548,877,601,910)` 内的 1,217 个像素，眼线区域、发型和轮廓、整把剑、双靴、场景和两行可编辑文字不变。关闭标签页、重新打开并导出 1080×1920，两个项目均与补光首导出 `dc670527…` 逐字节一致。删除补光层恢复基线 `1529a2c1…`。图层坐标由夹具写入现有编辑器模型。此次零新增供应商请求、提交和费用。 [回执一](native-02/receipt.json) · [回执二](native-03/receipt.json)

原生补光导出 SHA-256 为 `dc6705275799071c8613c4372a2a418129db60c4a89fe2d614204ce594e6f7cb`。坐标脚本可对公开的两张源作品和回放导出重新计算数字。

## 原生复跑

用干净的 `8a63b2368e60a4c612ddcf8ba09ce1bc4b938887` 和 dist `f7b7ee9c088e78766b44d826d95896d4f3ec4d97`，系统 Chromium 及项目测试依赖。锁定源为实付透明角色 `ca4c9b54…` 和 HiDream 开屏 `3dc02f56…`。运行器仅允许回环网络。 [Chromium JUnit 一](native-02/browser.xml) · [Chromium JUnit 二](native-03/browser.xml)

```bash
COMFYART_REPO=/path/to/ComfyArt \
COMFYART_TEST_PYTHON=/path/to/test-env/bin/python \
SPLASH_LAYOUT_ALPHA=/path/to/paid-alpha.png \
SPLASH_LAYOUT_BACKGROUND=/path/to/paid-hidream-splash.png \
SPLASH_LAYOUT_OUT=/tmp/splash-local-fill \
bash fixture/run.sh
```
