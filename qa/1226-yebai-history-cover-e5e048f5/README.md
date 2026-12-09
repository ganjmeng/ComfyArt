# 野白 B 从同一原生历史接续可编辑竖封

实际 Chromium 使用精确 `e5e048f5a00d1706808d911a8cd6ef5919e13156`，tree `3bf6f963ab18d139c43a1a24c3002b0aa46af0f7`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。QA 为导入 ZIP 内的方向复核，不代表原会话当事人批准方向。Stage 2 正式发布继续 HOLD。无新增供应商调用或费用。

![实际 Chromium 中，同一历史会话的 B 理由和可编辑竖封同时可见](history-and-cover.jpg)

通过真实入口导入 QA ZIP，确定性的测试规划器只负责两次共享 `skill` 和一次 `ask_user` 的调用顺序。ZIP 导入、问题卡、保存、历史取回及后续共享画布工具由实际应用处理。画布续作由测试按持久化的 B 选项执行。三项缩图分别核对实付 A/B/C 原件字节，默认均未选。QA 选择 B「Darkroom Field」并填写三个选择理由，重开同一会话后验证选项、理由与缩图，后续 turn 收到历史记录作为上下文。当前画布从所选 B 对应的原生选项 URL 读出真实原件，并绑定同一 SHA-256 `bc78272a636079d388c14b2367b2704fb95e565681f494fa6c1842709b576366`，本地导入三张原图以后在同一重开项目内接续安排。[选择历史](history-reopened.jpg) · [ZIP 回执](receipt.json)

共享 `place_image` 指向同一原生 B 资产，保留四个独立文字层和六个独立形状。原生 1536×2048 `export_artboard` 和冷浏览器正常画板工具栏 1× 下载逐字节相同，SHA-256 `ca482af292805fd57f5305959a0730b2c44e9092ea227a33042fee896d2c32b9`。同历史版本的 PNG 与独立排版细修版完全一致，390 px 预览也一致。供应商平台的报价、上传和任务都是 0。[冷下载](cold-toolbar.jpg) · [画布回执](cover-receipt.json) · [原生工具调用](cover-native-tools.json) · [JUnit](browser.xml)

同案 [方向与竖封对照图](https://github.com/ganjmeng/ComfyArt/blob/2ce4145a8284b667bd4775bad9b54431a48cb6bd/qa/1226-yebai-editable-cover-e5e048f5/same-stage-b-and-qa-cover.jpg) 及 [1× PNG](https://github.com/ganjmeng/ComfyArt/blob/2ce4145a8284b667bd4775bad9b54431a48cb6bd/qa/1226-yebai-editable-cover-e5e048f5/refined/cover-1x.png) 在原独立试排档案。独立发布包在另一次 Chromium 回放通过并导出相同 PNG。 [独立包复跑 JUnit](independent-bundle-replay.xml)此轮测试覆盖的是原生同历史选择及本地画布续作，未触发 Stage 2 报价。先前 #1100 intake 变体的模拟报价卡超时仍按其自身范围保留。

## 复跑

从[固定原件索引](https://github.com/ganjmeng/ComfyArt/blob/2ce4145a8284b667bd4775bad9b54431a48cb6bd/qa/1226-yebai-editable-cover-e5e048f5/originals-index.json) 准备图片。测试需要 Cloud Chromium、已有 QA venv 和能从本地 Git 对象访问 e5 版本的 checkout。脚本清空环境且仅绑定回环服务器。第二个位置参数为尚未创建的输出目录。

```bash
REVIEW_BOARD_DIR=/path/to/archived-paid-boards REVIEW_LOVART_B=/path/to/turn2-03.png \
  bash fixture/run-exact.sh /path/to/ComfyArt /tmp/yebai-history-cover-new
```
