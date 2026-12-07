# #1117 主干同步候选与真实原件离线回放

候选 `0e14067f3d357359627e4413536af35430d63c37` 同步主干 `9db92755`。构建产物树 `e9e871a0d0a012f5b330fc81fa8dc6f68115a2a6`。TypeScript 检查及 Vite 构建通过。 [候选提交固定记录](candidate-final-pin.txt)

合并后的共享比例、历史 #710 和相邻技能断言合计 980 项定向通过。在候选 exact dist 上，旧版 #710 的 5 项 A-class Chromium 用例均通过，保留来源单引用及开始、跳过、重规等断言。 [定向日志](targeted-final.log) · [浏览器 JUnit](a-class-final-native.xml)

候选版本与实付原件的来源版本各自核对。原四槽和单独补拍使用两次断网浏览器回放。四份原始交付和一份补拍交付的画布 SHA-256 分别与 `8cde3ad3` 所产原件一致，供应商新增 US$0。补拍自检为 1/1。裁切和机位的独立审图结论见实付台账。 [原四槽回放](four-slots/receipt.json) · [单槽回放](replacement/receipt.json) · [视觉与实付](../1117-pose-fission-replace-03-8cde3ad3/README.md)

该候选的完整离线发布门禁已在 GitHub Actions 启动。 [完整发布门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47793427323)
