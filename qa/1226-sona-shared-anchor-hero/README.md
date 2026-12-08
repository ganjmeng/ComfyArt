# SONA Mini 2 实付锚点与首屏复核

沿用 #1103 的历史简报、B/C/A 答项和两侧实际结算的原件。项目初始没有提供产品图，两边各生成自己的产品锚图，再以各自的锚图做首屏。左侧首屏是 2048×1152，右侧是 2560×1440，均为完整 16:9 PNG。ComfyArt 历史对照运行使用固定规划回包和真实 WaveSpeed 成品。右侧首屏历史单张 US$0.1035，左侧 66 积分涵盖锚图和三张分区。[冻结简报与原件](https://github.com/ganjmeng/ComfyArt/pull/1109) · [右侧账务与回执](https://github.com/ganjmeng/ComfyArt/tree/8b1cf3634bc8228bee4312074e9c79f11aa767f0/qa/1109-sona-native-b53bd57/paid)

![两侧实付原图及旋钮、机身的宽度标注](sona-anchor-hero.jpg)

| 量测 | Lovart | ComfyArt |
| --- | --- | --- |
| 旋钮宽／机身宽，锚图 → 首屏 | 约 43.1% → 43.0% | 约 31.5% → 31.7% |
| 首屏机身宽／画面宽 | 约 30.2% | 约 29.1% |
| 首屏机身中心距画面左边 | 约 68.8% | 约 73.1% |

量测以同为 640 px 宽的预览手工标注。百分比描述这些画面中的可见形状，受视角和边缘读数影响。两边各自延续了锚图的旋钮比例，同时给出了不同的工业外形。独立审阅也确认了两边都有银灰圆柱、顶旋钮和穿孔网罩。[标注坐标](landmarks.json) · [原件 SHA 和量测回执](receipt.json)

Lovart 原始首屏有页首导航、主次行动入口、标题和三条明示卖点，并以斜向石台增加纵深。ComfyArt 原始首屏把产品名和一句英文文案作为第一阅读层，使用连续冷灰背景。三条明示卖点在右侧核心卖点分区出现，右侧首屏仍缺这些文案以及视觉导航和主次行动。针对官网首屏的信息层级，此对仍为 HOLD。此次观察的是两张完整静态原件。后续独立制作的原生 CTA 和手机版本已有单列证据。[Lovart 历史原图](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/product-website/lovart/originals/turn2-02.png) · [ComfyArt 历史原图](https://github.com/ganjmeng/ComfyArt/blob/8b1cf3634bc8228bee4312074e9c79f11aa767f0/qa/1109-sona-native-b53bd57/paid/supplier-hero.png) · [原生首屏和规格入口](https://github.com/ganjmeng/ComfyArt/pull/1109)

## 同一参考原件的下一轮用例

固定右侧已购 2224×1664 锚图为双方唯一内容参考，复用新用例里的同一句指令和同一个 16:9 单首屏交付范围。验收记录旋钮、机身、网罩和标识对参考的保持，三条明示卖点、导航、主次行动、可编辑对象和各自的实际文件规格。外部 Skill 用标准 ZIP 和通用画布／报价工具。[外部 Skill ZIP](shared-anchor-hero.zip) · [固定用例和验收](shared-anchor-hero/case.json) · [锚图原件](https://github.com/ganjmeng/ComfyArt/blob/8b1cf3634bc8228bee4312074e9c79f11aa767f0/qa/1109-sona-native-b53bd57/paid/supplier-anchor.png)

在精确组合 `5688c56103d6388a81ae0fdb6419568218dfa175` 的 Chromium 中经正常入口导入 ZIP，选中技能和原图，校验储存的 `case.json` 与被选参考的原始 SHA 并填入同一句请求。两侧新生成仍待验。本轮供应商生成请求及新增费用均为零。[导入回执](import-receipt.json) · [Chromium 报告](browser.xml)

![ComfyArt 中的同源原图、已选技能与参考标签](comfyart-ready.jpg)

以原件目录为输入运行 `python compare.py /path/to/archive /path/to/output`。双跑对照图和回执逐字节一致。用锚图替代首屏的反例触发 SHA 校验，输出目录未生成。

浏览器复跑沿用 #1232 的共享回环夹具，调用 `bash replay-import.sh /path/to/ComfyArt /tmp/sona-shared-anchor /path/to/supplier-anchor.png /path/to/shared-fixture`。[共享夹具](https://github.com/ganjmeng/ComfyArt/tree/6faa85e503758e8113038c95c91ac9d1e59ffabb/qa/1226-shared-artboard-export-6b3db47f/fixture)
