# M21 · 官方门禁两项回归的修复

首次原版 Gate 48018975207 在完整候选 a433b633 跑到退出码 1。17 条历史失败均未复现。新出现两项失败，Python 6,661 项通过、26 项跳过，浏览器 214 项通过，Node 462 项通过，TypeScript 与构建通过。

- Portrait Studio 的模型表文件哈希断言仍固定在旧 Wan 目录。确认文件只新增已核实的原生静音视频档位及 0–2 张 PNG 的组合合同后，更新此锁的哈希。产品与报价规则沿用 a433b633。
- Yingzao 深链接用例在等待了固定 500 ms 后读整个输入区，实际技能列表还在请求。独立核验暂缓真实本机技能列表响应，在绿 d90f0c18 和首次 a433b633 上都精确复现 `Fake` 和零技能标签。释放响应后两版显示完整 Yingzao 标签，品牌按钮仍在，隐藏提示为零。新断言等待正确标签，继续检查原有品牌按钮和提示状态。

![技能列表回执前的原生输入区](yingzao-race/candidate/before-catalog-response.png)

![技能列表回执后的原生输入区](yingzao-race/candidate/after-catalog-response.png)

修复候选 `be44c45a91eb30872a75a024288c1dfc70101c4c` 只包含两份现有测试文件变更，前端仍是 `ebcbd2d898ecb437fd5d91826faa9f9a849fffc4`。在该确切源码上 98 项定向全过，便携复跑另有两个通过。小型本地工作树首次缺少已跟踪的封面夹具，补齐 Git 原 Blob 后完整定向集无失败。

[红色官方 ZIP 核验](../911-goal-gates/48018975207-m21-reference-official.public.json) · [本地机器回执](gate-fix-local-receipt.json) · [定向 JUnit](gate-fix-local.xml) · [受控回放的原件与脚本](yingzao-race/README.md) · [第二轮原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48022008235)

精确 be44c45a 的正式复验退出 0，6,662 项 Python、215 项端到端、462 项 Node 通过。首跑两项和 17 条历史失败均未复现，新增零。两轮 ZIP 都已核验。 [第二轮原版 Gate ZIP 核验](../911-goal-gates/48022008235-m21-reference-recheck.public.json)
