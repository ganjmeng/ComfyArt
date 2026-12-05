# #1156 迟到的等待回执结算到原运行

堆叠提交 `1eae8d00e305a707ed791582f664e3160e1f99c8` 基于 #1147 `584620416042fc0bfd22a6c6659670eff03b26ef`。Hermes 和 DeepSeek Harness 共用图片报价和运行账本。关轮后继续接收已进入处理的 `generate_image` 或 `wait_generation`，使用原运行的租约结算。最后一条回执结束时释放租约。

旧提交 `bb1e317` 能收到迟到的退款回执，但账本仍记模拟 US$0.18。修补后，正常和迟到退款都按一项 US$0.09 处理，重复退款只扣减一次，新轮账本保持独立。回执要求保留扣费时维持原金额。浏览器异常或取消后，原运行释放租约。正常和迟到两组各只有一个模拟提交。

堆叠提交通过 195 项定向测试，覆盖本机 ACP 子进程、HTTP、真实 Start 路由、SQLite、报价恢复和停止。晚到等待的修补通过 89 项相关测试。独立复审在堆叠提交上通过 23 项定向测试和两项追加探针，核对不同项目、同 chat 新轮和旧轮之间的隔离，以及恢复时 PNG 只回放、另获批 JPEG 可提交。真实供应商调用与费用均为零。

[195 项输出](stacked-regression.log) · [修补前复现](bb1e317-late-refund.log) · [修补后复现](fixed-late-refund.log)

[既有 Chromium 确认卡证据，拍摄于 `6cc4e72`](https://github.com/ganjmeng/ComfyArt/blob/3fb099235a41817b9e393b51c547efb527352ab7/qa/offline1155-acp-6cc4e72/REPORT.md)
