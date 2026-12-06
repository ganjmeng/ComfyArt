# #45 用量候选同提交完整门禁

GitHub Actions 已完成，原版 `scripts/gate.sh` 在隔离网络内退出 0。源提交为 `0e1b490f20d53bd2013f84d0def14799849d2408`，源码树 `39303c298d5a91dcb807fa86959acc34ef883662`，前端产物 `3259d5a6b25cfadc54d7632549410a2459cc5aee`。触发工作流的临时提交只更新固定门禁任务，不属于被测源码。 [GitHub Actions 47679397464](https://github.com/ganjmeng/ComfyArt/actions/runs/47679397464)

- UNIT 6,786 通过、26 跳过，包含 463 个 Node 用例。
- E2E 218/218 通过。
- 独立 Chromium 真实原件回放 2/2，使用一次批准完成两个本机提交，Usage 全表显示两条。 [浏览器回放报告](../1138-native-usage-0e1b490f/REPORT.md)

[原始工作流计数输出](hosted-counts.log) · [移动尺寸真片回放](../1138-mobile-original-playback/REPORT.md)
