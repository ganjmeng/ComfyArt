# #1259 · 将尺寸绑定到对应画板，并区分 JPG 输入与 PNG 交付

实际 Chromium 用同一 Composer 原文、固定画板与参考图 ID、相同原件和工具调用，回放基线 `244d7feac46794e8315ee98cf7ad21698a48e7a7` 与最终候选 `b914a5b535eccaa132b384fedd002f9d54c89dba`。最终 tree `ffc772e000fb85ff9cb6bfaa0ad305186376007b`，两版 dist 同 `d97f6dc535852a6912faa0757e69d7127f85ca72`。规划器使用确定性的本地文字响应。实际应用负责 Composer、共享 MCP、画布渲染、持久化和终态自检。没有图片外传、费用或媒体供应商请求。[基线 JUnit](baseline/browser.xml) · [最终 JUnit](candidate/browser.xml) · [三版本配对](paired-cases.json)

![实际 Chromium 中的野白 B 与 SONA 原生归档，右下为本机 JPG 参考](native-input-boards.jpg)

测试将真实的野白 B 竖封和 SONA 首屏存档置入各自尺寸的原生画板。四组的真实 1× 导出均与对应归档逐字节一致。SONA 的 2× JPG 是本机以归档 1× PNG 转码的 2560×1440 参考，实际 Composer 以固定图层 ID 在原文点名它的倍数与格式。[野白 1536×2048 原件](https://github.com/ganjmeng/ComfyArt/blob/2ce4145a8284b667bd4775bad9b54431a48cb6bd/qa/1226-yebai-editable-cover-e5e048f5/refined/cover-1x.png) · [SONA 1280×720 原件](https://github.com/ganjmeng/ComfyArt/blob/780b15912ff452773762a3ba1f510a34162302ce/qa/1226-sona-local-native-shadow-49799824/native/exact-01/after-1x.png)

| Composer 输入 | 基线 244d7fea | 中间 0ea9c18d | 最终 b914a5b5 |
| --- | --- | --- | --- |
| 两个 ID 对应各自正确尺寸 | 通过 2/2 | 通过 2/2 | 通过 2/2 |
| 互换两个 ID 要求的尺寸 | 误过 2/2，用户看到成功句 | 拒绝，核验 0/2，成功句未显示 | 拒绝，核验 0/2，成功句未显示 |
| `参考图 <id> 为 2× JPG`，同一请求交付 SONA 1× PNG | 真实 PNG 已导出，自检失败 | 通过 1/1 | 通过 1/1 |
| `参考图 <id> 是一张 2× JPG 输入`，同一请求交付 SONA 1× PNG | 真实 PNG 已导出，自检失败 | 自检仍失败 | 预期、有效导出、核验均为 1，终态通过 |

互换尺寸测试中的工具收据和像素仍是画板的真尺寸。最终候选对新增测试中的两种 JPG 表述均定向读取同一张 SONA 画板两次，匹配真实导出版本，随后展示并保存完成句。[基线回执](baseline/receipt.json) · [中间回执](intermediate/receipt.json) · [中间量词反例截图](intermediate/jpg-counted-terminal.jpg) · [最终回执](candidate/receipt.json)

![基线在互换尺寸后误报完成](baseline/swapped-terminal.jpg)

![最终候选拒绝把两个正确文件计入错误的 ID 与尺寸配对](candidate/swapped-terminal.jpg)

![最终候选接受包含完整量词句的 2× JPG 参考与实际 1× PNG 交付](candidate/jpg-counted-terminal.jpg)

## 复跑

准备上述两个固定 PNG 的本机路径。脚本使用内存临时 checkout，环境清空，网络只允许回环，并对 JPG 长句要求终态核验成功。第四个参数需为新的输出目录。

```bash
REQUIRE_COUNTED_JPG=1 YEBAI_ARCHIVED_PNG=/path/to/yebai-cover-1x.png \
SONA_ARCHIVED_PNG=/path/to/sona-after-1x.png \
  bash fixture/run-exact.sh /path/to/ComfyArt b914a5b535eccaa132b384fedd002f9d54c89dba candidate /tmp/export-contract-final
```

基线将版本换为 `244d7feac46794e8315ee98cf7ad21698a48e7a7` 并用 `baseline`，去掉 `REQUIRE_COUNTED_JPG=1`。复现中间版本保留 `candidate`，换成 `0ea9c18d8be1116bc8146806244b5064b2b49f5d`，同时去掉 `REQUIRE_COUNTED_JPG=1`，其量词句按观察记录。

最终候选的 340 项定向回归全通过，包含输入只作参考、真实其他导出格式与倍率、已点名画板的尺寸绑定、明确生成和报价分流。中间版本在完整量词语句上的红证据与最终修订后的绿证据均保留。 [定向回归](focused/) · [最终精确 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48291540026)
