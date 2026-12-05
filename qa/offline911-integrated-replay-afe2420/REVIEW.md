# #911 最新本地整合回放

候选 `afe242022595d2a6e3706756357ce132806be982` 以 `f8f18d4933f54b117b50a3b4d241fa6823967989` 为第一父提交，另外三个父提交分别是 #1160 `c7a80f5a34fddbfff2555fc31d092f6172e55aee`、#1169 `c5a469babbd7bc63c1463d68ade7e854fa94bea9` 和 #1170 `6b57fe7c10c0efcdbdb15f17a75aa5a054563d6a`。

按 #1160 上一已整合提交 `31029f3` 计算本轮增量，按 `9db9275` 计算放大与门禁依赖暂存变更，三个补丁均可无冲突应用。由合并后的源码统一重建 `dist/`，两次构建均得到 Git 树 `dc3be69a8b72847844956284496a2c96b6767f76` 和 148 个文件。PPT 与 CRT 的结构化输出、共享批准和恢复配置以此前整合的源码为准。 [构成、路径和打包检查](composition.txt)

## 离线定向结果

978 项定向通过，涵盖严格报价范围、SQLite 恢复、ACP、PPT、CRT、WaveSpeed 和门禁依赖暂存。严格报价范围外的生成请求保留清晰的工具错误，完成摘要按实际获批提交计数。门禁的两个 Bash 文件语法检查通过，同文件系统真实探针确认仍为硬链接，并保持暂存目录 inode 与相对符号链接。 [定向日志](targeted.log) · [实际暂存探针](gate-same-filesystem.log)

## 固定 brief 的 Chromium

| 技能 | 本机应用流程 | 证据 |
| --- | --- | --- |
| AURA·K PPT | 零预选问询，一条模拟报价，Start 返回 HTTP 202 后仅一次 `16:9 / 2k` 模拟提交。2304×1300 校准图经共享尺寸锁处理后以 2048×1152 放入画布。 | [问询](ppt-question.png) · [报价](ppt-quote.png) · [模拟画布](ppt-mock-canvas.png) · [实际模拟请求](ppt-evidence.json) |
| PULSE-84 CRT | 三题零预选，脚本提议两条各 5 张，页面仅显示一条模拟报价。Start 返回 HTTP 202 后仅一次 `4:3` 模拟提交，单张 2048×1536 校准图进入画布。 | [问询](crt-question.png) · [报价](crt-quote.png) · [模拟画布](crt-mock-canvas.png) · [实际模拟请求](crt-evidence.json) |

两项 Chromium 场景均通过。Lovart 的付费左图沿用固定归档，右侧真实视觉验收仍由对应 PR 承接。 [Chromium 日志](browser.log) · [Lovart AURA·K](https://github.com/ganjmeng/ComfyArt/tree/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual) · [Lovart PULSE-84](https://github.com/ganjmeng/ComfyArt/tree/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface)

## 放大档位

实际本机 Chromium 从工具首页上传 512×512 图并分别选择 2K、4K 与 8K。三次模拟 WaveSpeed HTTP POST 各自使用 `target_resolution=2k`、`4k` 和 `8k`，与选择一致。默认放大模型只收到档位字段。 [2K 请求](2k-wire.json) · [4K 请求](4k-wire.json) · [8K 请求](8k-wire.json) · [放大界面](upscale-4k-zh-light.png) · [三个回归日志](upscale.log)

本轮实际供应商调用和费用均为零。隔离工作树 `/workspace/scratch/comfyart-911-gate-ready-latest/ComfyArt` 已清理测试时创建的依赖符号链接，可作为后续完整门禁输入。完整门禁、远端 PR 更新和签署分别由原流程处理。
