# #1100 选择 B 后的报价前引用反例

在 `93f1752eba0ffb91e49ab22fdbc535d03add2746` 的本机 Chromium 复用固定 brief 和两轮锁定答项。方向卡展示三张已落图方向板，实际选择 B。模型替身随后在报价与提交均写入方向 A。第二次确认后供应商替身收到了 A 的真实字节，且本次运行以完成结束。与 B 原件 SHA-256 的严格断言失败。

现有确认范围能拦截报价与提交之间变化的内容引用。报价前仍需要以服务端验证过的方向选择约束并展示引用。普通聊天展示块不作为授权来源。这条反例和同提交的数量验收分别记录。本轮真实供应商调用和支出均为零。

[请求与字节回执](evidence.json) · [结构化摘要](SUMMARY.json) · [独立复审设计](INDEPENDENT-REVIEW.md) · [回放断言](test_creator_replay.py)

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium ./replay.sh /path/to/ComfyArt 93f1752eba0ffb91e49ab22fdbc535d03add2746 0c3b7d69216f3c7d0a918742877bfd2c6e2d12f5 e3b98d45348a7b7222b320075bc2f4287c257f87 /path/to/new-results cover-implicit-count
```
