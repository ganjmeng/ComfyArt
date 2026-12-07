# #31 七分身两次单张实付复验

2026-12-07 用同一冻结照片完成两次单张实际生成。两次均经产品内原生报价及确认，每次一行、一张 3:4 竖版 2K、一个 WaveSpeed 任务。原图两次都保留了肩包和同侧肩带，严格七分身裁切仍未通过。 [需求 #1108](https://github.com/ganjmeng/ComfyArt/issues/1108) · [候选 #1188](https://github.com/ganjmeng/ComfyArt/pull/1188) · [原照与验收条件](../1108-single-three-quarter-acceptance/README.md)

| Lovart 原版 | ComfyArt 第一次实付 · 57d9fb06 | ComfyArt 复验实付 · 5eb2cd61 |
| --- | --- | --- |
| ![Lovart 冻结七分身](../../911/lovart-ai/portrait-studio/result-02.png) | ![第一次供应商原件](first/three-quarter-original.png) | ![复验供应商原件](reframed/three-quarter-original.png) |

![复验报价后的原生画布截图](reframed/03-paid-native-canvas.png)

两位审阅都确认全头和双肩完整，橄榄色花纹包在人物左侧、画面右侧，原肩带自然连到同侧包身。心形吊坠、深色腰带、黑白叠穿、卡其裤及自然肤质都保留。两次均未露出鞋或脚踝。第二张腿线稍直，一位审阅者看到了更易分辨的裤腿，另一位认为贴合仍明显。两人均无法确认两个膝关节轮廓清楚、下沿到达两侧小腿中段。Lovart 拍摄更松，膝下留量与腿部斜线更明显，且有直视镜头和轮廓光。两侧背景色块中位 RGB 为 Lovart 182/172/168、首张 169/163/161、复验 151/145/141。读取方法沿用原验收回执，作为色调观察。 [验收条件](../1108-single-three-quarter-acceptance/receipt.json)

| 运行 | WaveSpeed 任务 | 产品落板 | 媒体实扣 |
| --- | --- | --- | --- |
| 第一次 | 07ec94ee603d4fc18a68d9452957a26f | 供应商原件与原生落板回执均保存，落板下载未单独核对 | US$0.1035 |
| 复验 | 6e41aebbb2fd47cdbbde17129d4d38b1 | 画布下载与供应商原件 SHA-256 一致，1664×2224 PNG | US$0.1035 |

两次后台自检均为目标 1、生成 1、落板 1、缺失 0。两次最后一次 DeepSeek 调用均被隔离夹具的图片白名单拦截，收尾状态为 error。浏览器报告保留失败原样。第二次确认了画布 HTTP 下载，没有追加付费任务。媒体余额 US$10.00884 → US$9.90534 → US$9.80184，共实扣 US$0.207。工作期间五次运行共 26 次带 usage 的官方 DeepSeek 请求，按运行时费率估算 US$0.017232456，最终以供应商账单为准。三个报价或预提交检查未生成媒体。 [第一次回执](first/evidence.json) · [复验回执](reframed/evidence.json) · [合并回执](receipt.json)

## 回归

旧候选在模型传入字符串 three_quarter 时把计划默认为三张，尽管原生报价只有一行。守卫在 Start 前阻断，零媒体提交。5eb2cd6185545cba77ed103a15293c5b8d96d3be 修正在已有计划入口归一为一槽，并澄清工具参数。四个受支持的单景别键旧版均复现失败。修复后定向测试 428 项通过。第二次官方规划返回单一的 three_quarter 景别，实际确认和提交均为一张。 [修复前回执](pre-start-canonical-scalar.json) · [四项复现](regression-red.txt) · [定向回归](regression-green.txt) · [修复提交](https://github.com/ganjmeng/ComfyArt/commit/5eb2cd6185545cba77ed103a15293c5b8d96d3be)

在本目录执行 sha256sum -c SHA256SUMS 可验证证据，中央回测入口为 python qa/911-visual-cases/check_replays.py portrait-studio。复跑夹具记录了冻结输入 SHA、两版 Git pin、正常交互与供应商边界，默认只允许正式规划及报价，开启一行真实媒体需要显式启用 paid。入口所需的共享隔离夹具见相邻的 product-packaging-native-befc01b/fixture。项目继续保留草稿状态，完整视觉、收尾回归及发布验收待完成。 [复跑入口](fixture/run.sh) · [测试用例](fixture/CASE-CROP.json)
