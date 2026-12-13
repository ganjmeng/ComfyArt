# #1214 · 立面之間 · 双方案顺序复验

基线 db455737，候选 cd9f9131。使用[同一份 CC0 原照](https://raw.githubusercontent.com/ganjmeng/ComfyArt/949eb135fd6818bf07f81aa0b8223f306c5afbf7/qa/911-identity-case-inputs/yingzao/yingzao-dihua-reference.jpg)。独立上传到 Reference 并放上画布。在隔离项目依次导入 AB.zip 或 BA.zip（本地文件名均为 dihua-layout-study.zip），在 Composer 选择「迪化街原照展陳」，粘贴 brief-zh.txt、空行和 workflow.txt。包内版式仅改变选项顺序。新项目重开时勿同时安装两个同名包。

A 是左对齐、96px 边距、图下副标，照片占 43.1%。B 是中轴通栏，照片占 56.25%。两位独立 AI 评审先看真实原生导出，均偏好 B 的街屋连续性和小尺寸层级。384px 宽时，B 主标 70.5px、说明 13.5px。对比 [Lovart 通用 Agent 的同案输出](https://raw.githubusercontent.com/ganjmeng/ComfyArt/e73c65c2d37a57d374010eb76e9871e5ea436e56/qa/1214-pair-20261213/lovart.png)，B 的主标更重、图下说明更长，印刷需注意两侧裁切。两张 JPG 为原生稿缩览。

真实 DeepSeek 仅接收文本和七项工具，读取外部 ZIP 规格并在原生画布上执行。没有把图片像素发给模型。首版 AB 读取到末层高度 1，累计十次 add_text，在测试器二十次请求上限内没有交付。BA 成功。修复后两种顺序均选 B，10 / 12 请求，各四次 add_text、一次导出。冷开 Chromium 后通过工具栏下载 1×，两份都与独立脚本原生 B 的 SHA-256 一致。每次仅一个画板、七个子层，另保留独立原照。样本量小，验证了规格选择和交付，不能推断模型能看图审美或已超越 Lovart。回复未严格压到要求的一句。

results.json 包含主干 first/second 与候选 trial-AB/BA 的请求和结果，measured 是相同屏外位置独立脚本的四层高度，B3 为主干，B4 为候选。baseline.xml 为新增断言跑旧版，tests.xml 为候选。复测可只跑 pytest -q tests/test_native_artboard_export_1226.py -k test_mcp_export_saves_exact_png 并确认 Chromium 用例没有跳过。
