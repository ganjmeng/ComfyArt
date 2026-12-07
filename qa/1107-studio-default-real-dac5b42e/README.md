# #27 默认 A 真实棚拍与落板后运行异常

同一件冻结皇家蓝 T 恤，简报「用这件衣服做电商详情页的棚拍上身图，3:4竖版。不要加任何文字」。两张原生问卡分别选 A/A/A 及 A「暖米色色纸背景＋侧身站姿」。Lovart 原件 1536×2048，17 积分。历史 ComfyArt C 采用另一个背景和动作选项。本次正式试图在带通用来源校验的独立候选 `dac5b42e75ad18ac11f09e6f9adafd39ad6f7ab1` 上运行，配套 dist `7e250aee11c22de1a89c2b23c5acb395b2fafcf3`。官方 Draft #1107 仍在 `c2c0217`。 [选项、原衣、历史成片和来源校验矩阵](../1107-studio-default-source-guard/README.md)

| 核对项 | 结果 |
| --- | --- |
| 报价和来源 | 冷目录以 Sunburst 编辑 3:4 / 2K 对一张参考报价 US$0.1035。先在原生卡取消，官方零上传、零生成、钱包变化零。实付轮一次 Start、同参复核报价、浏览器两次认证当前来源、一次同 SHA 原衣上传 |
| 真实供应商 | 任务 `ddd9c6ae7fae4c13a51956c9d46c1189` 完成并返回一张真实 1664×2224 PNG，SHA-256 `ee95de95e4853082cb7054d27e2ed6dc7669054af9dc58af9ae1555658097c93`。报价前后均为 US$0.1035。终态异常后余额差未写入，供应商单任务回执不含账务字段 |
| 原生画布与终态 | 浏览器 `wait_generation` 回执成功放置一张图，自检为 1/1。随后聊天状态报 `lease_lost`，本轮原生结束断言失败。没有重复购买。Live 测试未走到最终下载哈希和 Usage 断言 |
| 零费原件回放 | 同版本普通回放 1/1，仍含一次确认、两次同参数报价检查、一次回环上传和一次编辑，原生聊天 Done，下载同源供应商 PNG 的全部字节 |

两位独立审阅者确认皇家蓝、落肩宽松版型、圆领、横向胸印、暖米棚拍和侧身站姿符合要求，未见新增文字。新图更暖、更紧，手插袋让一侧下摆略微抬起。头顶有少量头发被画框裁切，印花细节有重绘。服装展示范围通过，美学精确裁切、运行结束和发布签收仍待验。问答和计划器回包固定，供应商报价、编辑与媒体是真实记录。

![冻结原衣、Lovart A 实付、历史 C 实付和本次 A 实付](review/paid-original-comparison.jpg)

![当前真实生成已经放到原生画布](live/04-canvas.png)

- [WaveSpeed 原件](live/supplier-original.png) · [供应商流水](live/supplier-ledger.jsonl) · [真实原生回执与终态](live/evidence.json)
- [取消报价回执](quote/evidence.json) · [原件零费回放与下载哈希](replay/evidence.json)

## 复跑

准备固定版本的 ComfyArt、归档原衣 PNG、Python 测试依赖、Playwright Chromium 和 C 编译器。以下脚本只读已购原件及本机回环，不读供应商凭证。

```bash
STUDIO_QA_PYTHON=/path/to/test/python \
bash fixture/run-replay.sh /path/to/ComfyArt /path/to/garment-input.png /path/to/fresh-output
```

设置 `STUDIO_LOOPBACK_RESULT_DELAY` 可指定本机生成返回前的处理秒数，覆盖跨越普通运行租约的等待路径。

100 秒延时回放复现了真实运行问题：图已经放置，自检 1/1，随后聊天报 `lease_lost`。夹具只有一次 Start、一次回环上传和一次编辑。无需新的供应商调用即可复现。共享循环的续租与收尾在 #395 跟踪。 [延时回放回执](replay-delayed/evidence.json) · [失败 JUnit](replay-delayed/browser.xml)
