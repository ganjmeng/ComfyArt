# #1264 已审图片槽的原生回放

KuroBrew 外部 ZIP 的问答明确把用户在 A 与 B 之间的选择用于下一个网页的图片槽。当前候选 `52196d36` 在问答发出、用户提交和 HTML 放置前核对源图。原生画布回执和已保存网页持有核对后的字节。仅在这条用户已确认的静态槽路径启用。 [最终源码版本](candidate-pins.json) · [178 项最终定向测试](verification.json)

## 已执行的端到端证据

固定规划器用于 Chromium 回放。媒体均来自已归档的真实实付图。重新生成的费用为零。

| 前置候选错用 A | 前置候选正确选 B 并冷重开 |
| --- | --- |
| ![审查拒绝 A，网页未落板](candidate-ea7ecbf8-01/wrong-a/composer-terminal.jpg) | ![冷重开后的真实 390px B 刀盘图片预览](candidate-ea7ecbf8-b-03/correct-b/cold-preview-390.jpg) |

- 基线 `3ebc0e91` 上，应用接受 A 的 HTML 并错误报告完成。 [实际回执](baseline-3ebc/wrong-a/receipt.json)
- 前置候选 `ea7ecbf8` 的错图、缺槽和缺绑定均在网页落板前拒绝，实际网页命令为零。通用汇总卡却仍计入旧画布结果。 [错图](candidate-ea7ecbf8-01/wrong-a/receipt.json) · [缺槽](candidate-ea7ecbf8-01/missing-slot/receipt.json) · [缺绑定](candidate-ea7ecbf8-01/missing-binding/receipt.json)
- 同一前置候选的 B 在实际 320px 和 390px 预览、原生下载及冷重开都匹配原件，静态 `srcdoc` 的锚点仍会离开当前文档。 [字节与持久回执](candidate-ea7ecbf8-b-03/correct-b/receipt.json)
- 最终集成加入真实失败状态文案和新的受保护 Blob 预览。独立 Chromium 测试在这种预览上验证同一文档滚动、UTF-8 字体文本、禁用作者脚本和 Blob URL 回收。 [组件回放](sandbox-proof/README.md)

## 最终整套浏览器回放待验

自动审批服务提示用量已满，精确 `52196d36` 的整套 Chromium 启动未执行。最终提交还需实际 Composer 四路径回测，包含真实状态卡文案和锚点后 B 图像的冷重开。 [固定复跑入口](HANDOFF.md) · [已通过的定向测试](focused-final.xml)
