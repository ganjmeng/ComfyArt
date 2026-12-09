# #1261 明示改字后导出原生回测

基线 `f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679` 复现改字失败后仍报告完成。中间版本 `be6eb0376da2295dac4580aba2d184e3c3985668` 复现文字正确但落在另一画板时仍报告完成。候选 `71c3a061f1344e4110355b38df0807856865094a` 同时核对目标图层的文字、请求中明确指定的所属画板和 PNG 回执版本。候选 tree `30bdea58385f5dac8c2b9e54072a0bdaa0fb669d`，dist `0cb30f9ce364457fe2019ba1dfae84ec100d6083`。[成对核验数据](comparison.json)

| 原生 Composer 场景 | 基线 | 候选 |
| --- | --- | --- |
| 指定 SONA 层改字并导出两个画板。混批失败后规划器仍声称完成 | 错误完成句可见且入历史 | 自检拦下完成句，保留两张已验证的原尺寸 PNG 计数 |
| 仅要求导出两个画板。规划器发起同样的额外混批并收到错误 | 正常完成 2/2 | 正常完成 2/2 |
| 混批失败后仅重试目标文字层，并重新导出 SONA | 正常完成 2/2 | 正常完成 2/2。SONA 新版本和新 PNG，野白版本和 PNG 完全相同 |
| 目标层当前已是所需文字。规划器直接导出两图 | 正常完成 2/2 | 正常完成 2/2，无文字更新，两份 PNG 及版本维持当前值 |
| 改对文字但把图层移入野白 B。两画板都重新导出 | 中间版本显示错误完成句 | 自检拦下完成句，保留两张当前版本的 PNG 计数 |

![基线实际 Chromium 显示混批拒绝与错误的改字完成句](baseline/rejected-explicit-edit-terminal.jpg)

![候选实际 Chromium 在同一拒绝后显示终检状态](candidate/rejected-explicit-edit-terminal.jpg)

![候选实际 Chromium 完成同一图层的正确重试和两张导出](candidate/retry-edit-and-export-terminal.jpg)

![候选实际 Chromium 拒绝原生文字层留在错板后的完成句](candidate/matching-literal-in-wrong-frame-terminal.jpg)

SONA 画板的原生导出是 1× PNG 1280×720，野白 B 封面是 1× PNG 1536×2048。初始两张导出分别与冻结原件逐字节相同。SONA 按目标替换「铝镁合金声学腔体」为「铝镁合金声学外壳」后，旧导出仍能读取原字节，重新导出返回新版本。三份回执含实际工具结果、规划器所见的工具错误或成功回复、按 ID 核对的文字与画板，以及各次运行内的版本证据。[基线 JUnit](baseline/browser.xml) · [中间 JUnit](intermediate/browser.xml) · [候选 JUnit](candidate/browser.xml) · [基线回执](baseline/receipt.json) · [中间回执](intermediate/receipt.json) · [候选回执](candidate/receipt.json) · [冻结原件和 SHA](archive-inputs.json)

浏览器、Composer、画布工具、PNG 导出和持久化走实际应用。回环规划器以确定顺序发起工具，故意在混批拒绝或文字层移到错板后提出错误完成句。这一证据的范围是应用终态判定。供应商报价、上传、提交及新增用量均为零。

## 本机复跑

在已有离线 ComfyArt 依赖和 Chromium 的环境中，准备清单中四项归档原件、可读取指定提交的本机 Git 仓库和全新输出目录。

```bash
export YEBAI_ARCHIVED_PNG=/path/to/yebai-cover-1x.png
export SONA_ARCHIVED_PNG=/path/to/sona-after-1x.png
export SONA_SOURCE_PHOTO=/path/to/supplier-anchor.png
export SONA_SCENE_PROOF=/path/to/neutral/delivery-proof.json
bash fixture/run-exact.sh /path/to/local/repo-or-bare.git \
  f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679 baseline /tmp/named-edit-red
bash fixture/run-exact.sh /path/to/local/repo-or-bare.git \
  be6eb0376da2295dac4580aba2d184e3c3985668 intermediate /tmp/named-edit-wrong-frame
bash fixture/run-exact.sh /path/to/local/repo-or-bare.git \
  71c3a061f1344e4110355b38df0807856865094a candidate /tmp/named-edit-green
```
