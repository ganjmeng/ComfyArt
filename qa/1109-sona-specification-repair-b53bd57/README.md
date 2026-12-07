# #26 SONA 规格图单独实付复验

本轮采用 #911 冻结的 SONA Mini 2 简报和三个实答。Lovart 左侧四个原件来自 66 积分交付。右侧最初两次原生确认扣款 US$0.4005，三张分区与锚图共四个实付 PNG。锚图、首屏和卖点先通过独审。第一张规格图漏填本代三项，留作失败证据。此次只用锚点原件重新制作规格图，其余三图保持原始字节。 [最初四图、报价、回放与桌面及手机 HTML 预览](../1109-sona-native-b53bd57/README.md)

![左列 Lovart 冻结原图，右列 ComfyArt 锚图、首屏、卖点和新规格原件](review/sona-originals-comparison.jpg)

两位独立审阅者同意用新规格图纳入三分区套装。现款右栏完整填入铝镁合金、360° 全向和 24 小时，上一代未知数据均保留长横线，双语概念脚注保留。银灰圆柱、顶部单旋钮、深色网罩和底圈标识延续同一产品，冷灰色调与首屏和卖点一致。820px 可读，390px 等比缩小的脚注较小。「产品 / Feature」列标题中英略不一致。此结论限静态分区图。 [逐张原件哈希](review/originals.json)

![独立审阅用规格补图](review/review-820.jpg)

## 交付与回测

- 精确源码 `b53bd57bace00add57b20f75f9b6a733c3fc2f0a`，tree `ea5809049a1071a4964142681daaa6ec21540b4f`，dist `5a0fff1c51f562aeedb9defa76956fdfd3f614c5`。正式 Draft #1109 和默认规划的生产签收待办。 [候选固定信息](pins.json) · [实际默认规划结果](../1109-sona-real-planner-b53bd57/README.md)
- 官方 Flare Edit 16:9 2K 报价 US$0.1035。预验取消，零上传零生成。实付浏览器同报价，一次 Start、一次上传、一次生成，done。钱包与 Usage 均为 US$0.1035，SONA 媒体累计 US$0.504。输入锚点 SHA-256 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`。 [供应商官方报价](official/evidence.json) · [画布与实付](paid/evidence.json)
- 规格原件 2560×1440，画布导出和零费回放 SHA-256 同为 `39285344e90a7dd0880c6e0578d3bac487fe57f66678f9846aaab604603187d5`。回放锁定回环、无供应商凭据，Chromium 1/1。 [PNG 原件](paid/supplier-specifications.png) · [画布截图](paid/03-final-canvas.png) · [回放回执](replay/evidence.json)
- 精确源码托管门禁通过 6,724 个单测和 252 个 E2E，26 跳过，退出 1。失败集合与主干基线的 17 项完全一致，新增 0。正式门禁仍待。 [精确运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47825968505) · [官方制品核对](ci/1109-exact-47825968505.json)

- 前端 dist 完全一致的支持性对照 `e8ea3bd8` 复用主干护栏，关闭 17 项既有失败。门禁退出 0，6,745 项单测、26 跳过、E2E 265/265。另过 190 项定向和 1 项原件浏览器回放。此验收关联独立对照 tree 与官方制品，#1109 草稿正式审批仍待。 [整合门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47830807194) · [官方制品核对](ci/1109-support-47830807194.json) · [原件零费回执](ci/support-local/evidence.json)

回放脚本依次接收候选工作树、全新输出目录、pins、冻结 Lovart 锚图、实付 ComfyArt 锚图、这次规格原件清单和官方预验回执。原件清单和 PNG 放在同一目录。默认可使用已构建的固定 dist，安装与仓库一致的 pytest 和 Chromium。 [脚本](fixture/run-raw-replay.sh) · [原件清单](paid/provider-original.json)
