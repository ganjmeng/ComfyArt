# KIGU #21 原生静态终稿回放

冻结 Lovart 终稿与 ComfyArt 的 2048×1152 PNG [同宽对照](lovart-comfyart-native-final.jpg)。此前通过阶段审图的真实 Before、After 为唯一图像源。对照图保留顺窗光、桌板前角、同一位置的笔筒和三支笔。左侧浅色杯印清晰，右侧保留原图细木纹。ComfyArt 左侧木板比 Lovart 偏暖偏黄，两边使用已经验收的不同来源。四处文案精确排版。

候选提交 `75f7993d557996ae708ec280fb88c0c0020728db`，tree `d1625937513ff25c3450251e82b8f0d1df75a7ec`，dist `bfb5aa1fd3ef4ba5900bf351c91148741928fe20`。#1092 原头 `cc678f3d` 和主干 `9db92755` 都是其 Git 祖先。前端已重建并保存 [分包差异](dist-diff-stat.txt) 和 [关键字命中](dist-search.txt)。

浏览器以冻结原句和两张实付 JPEG 开始。脚本模型读取实际内置技能后，调用真实本地 HTTP MCP 与 WebSocket 画布。共享工具创建一个画板，按同一裁切放置 Before 和 After，添加独立文字层，将物理 2048×1152 PNG 保存到本机。用户聊天里出现 PNG 链接。终态 done，自检为预期、生成、放置各 1。两个源图仍可独立编辑和引用。重开已保存的项目后，再次从原生导出面板下载 1x，字节与首次已交付 PNG 一致。无供应商报价、上传或生成提交，无外部费用。

[实际 2048×1152 PNG](green/agent-final.png) · [聊天与画布同屏](green/02-native-final-delivered.png) · [重开后的画布](green/03-native-final-reopened.png) · [最终回执](green/evidence.json) · [保存的项目快照](green/project-snapshot.json)

## 冻结反例与旧路径

之前实付的一张 Seedream Final 继续标为 HOLD。原件和画布同 SHA `574ad2dd2065efb016a79103dfa92109b4fb5e970b3bb2ec06a5d32e48ac238b`，Usage 和实扣各 US$0.04。实际像素 2560×1440，高于承诺的 2048×1152，且插入了错别字「效果示示 · 非实拍」并磨去明显木纹。本次原生终稿采用两张审核通过的单态原件，原付费终稿保留为审图反例。[实付反例摘要](paid-seedream-hold.json)

- 旧共享自检把中间裁切层误计为两张放置，并把已导出的正确 PNG 计为零。保留了这个自检红的完整终态；在同一声明式技能和真图下，旧红与新绿导出同一 SHA `81f89df1dd96f2d9ede554974869acef9cf33fee1de122e5c99ba09e9e21df53`。[旧自检反例](red/evidence.json) · [图像 SHA](artifact-hashes.json)
- 原来的已报价 Final 在产品代码相同的上一候选已验证可继续。替身 Start 保持一项确认、两次精确来源传输、一次模拟生成。Cancel 零上传、零提交。这两次是本地协议回测，供应商无新增任务。[Start](legacy-start/evidence.json) · [Cancel](legacy-cancel/evidence.json)
- 新的共享自检只承认可追溯本地 PNG、指定精确尺寸、哈希和仍存在的同一个原生画板。只创建框或裁切层无法通过，已报价的模型图也无法用画板替代。[上一产品相同候选的 130 项定向测试](complete-native-targeted-02.log)。本次只补旧 preset978 的 freeSpot Stub，产品文件与 dist 不变。[新头 #978 的 23 项定向测试](preset978-75f7993d.log)

## 可重复验证

[原生完整 Agent 回放](replay/)用上述两张真实 JPEG、当前 clean 候选和 Chromium。为 `CA_COMPARE_CHECKOUT`、`CA_COMPARE_AFTER`、`CA_COMPARE_BEFORE`、`CA_COMPARE_PYTHON` 和 `CA_COMPARE_HARNESS` 设置路径后，使用 `bash replay/run.sh /absolute/path/to/fresh-output`。回放脚本通过本机封锁层限制外部连接。旧原版门禁的红可对 `61dc6df1` 使用 `CA_COMPARE_EXPECT_END=old-self-check-failure`。旧付费结构的协议回放用 [legacy-replay](legacy-replay/) 下的脚本。

实际 PNG 随证据保留，重开下载原件另存于执行目录，两者 SHA 完全相同。此证据用于产品和设计评审，角色终签、正式门禁和主线合入仍待。
