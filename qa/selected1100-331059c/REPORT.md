# #1100 方向选择、备用行和报价重试验收

候选 `331059cb5862e6c28a9d94999e15cb4fdf378ad6`，源码树 `f068c661a0a58ec83915406e36eb38b63badb4fb`，打包树 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。八条 Chromium 回放使用实际应用页面、HTTP、MCP、SQLite 和画布。模型、报价和生成使用环回替身，真实供应商调用及费用均为零。

回放沿用 YEBAI LAB 简报和两轮冻结答项，在本机加入「头像 1:1。再给频道做封面。」验证不同画幅和选板后的独立封面。每次发出的完整 brief 和答项保留在请求记录里。 [固定输入和实际请求](wrong-quote/evidence.json)

| 用例 | 本机浏览器观察 |
| --- | --- |
| 错用 A 报价 | 选 B 后错报 A，路由、价格、卡片、上传、生成命令和供应商请求数均无变化。改报 B，新的实际 Start 才允许后续提交。 [拒绝](wrong-quote/04-selected-source-refusal.png) · [请求](wrong-quote/evidence.json) |
| B 已 Start，错用 A 提交 | A 被拒绝，批准的 B 行仍剩 1 次，无新上传或生成。改回 B 即可使用原批准。 [拒绝](wrong-after-start/04-selected-source-refusal.png) · [请求](wrong-after-start/evidence.json) |
| 选择 B 后暂停并 Continue | 浏览器 Continue 返回 HTTP 200，沿用原 run。先拒绝错用 A，再实时核对 B。重新报价及实际批准后，B 对应封面落图。 [暂停](continue-B/04-choice-paused.png) · [请求](continue-B/evidence.json) |
| 模型用 A 冒充 B 的缩略图 | 真实卡片按已放置的原件生成缩略图。B 的图和后续上传与实际 B 一致。 [方向卡](spoof-option/03-boards-direction-pending.png) · [请求](spoof-option/evidence.json) |
| 暂停后删除 B | Continue 保留原 run，重新校验画布时拒绝。无第二张报价或上传，已有 A 和 C 可见。 [拒绝](continue-stale/04-selected-source-refusal.png) · [请求](continue-stale/evidence.json) |
| 报价里插入备用方向 | 模型在 A、B 之间插入 `fallback:true` 备用行。实际报价仍三行，方向卡 A/B/C 标签、缩略图和对应原件逐一匹配。 [修复前方向卡](e635-red-fallback-label/03-zero-preselect-direction.png) · [修复后方向卡](fallback-label/03-boards-direction-pending.png) · [请求](fallback-label/evidence.json) |
| 一行已知未提交后的重报价 | 第一次批准三行，B 的提交前核价临时从替身 $0.04 变为 $0.06，浏览器收到 409。本机供应商替身已接受 A 和 C。价格恢复后第二张报价只含 B，用户再次点 Start，供应商最终顺序 A、C、B，各提交一次。选择卡仍按 A/B/C 显示，B 的原件与第三条真实本机提交相符。 [B 独立报价](partial-price-drift/02-before-start-2.png) · [三张方向板](partial-price-drift/03-boards-direction-pending.png) · [修复前请求](e635-red-partial-price-drift/evidence.json) · [修复后请求](partial-price-drift/evidence.json) |
| 两个同项目标签页 | 原页三条已接单任务经 Continue 落图，方向 B 独立封面仍在原页提交和等待。两次内部画布自检均由原页 HTTP 200 返回四个已放置的图形，较新页保持空白，最终放置 4 张。恢复 turn 由旧候选测得的 44.94 秒降至此轮 4.84 秒。 [双页过程和耗时](original-page/REPORT.md) · [原页封面](original-page/06-synthetic-cover.png) |

| 用例 | 实际 Start | 本机供应商生成 | 源图上传 |
| --- | ---: | ---: | ---: |
| 错用 A 报价 | 2 | 4 | 1 |
| B 已 Start 后错用 A | 2 | 4 | 1 |
| 选择 B 后 Continue | 2 | 4 | 1 |
| 模型伪造 B 缩略图 | 2 | 4 | 1 |
| 删除 B 后 Continue | 1 | 3 | 0 |
| 报价含备用行 | 2 | 4 | 1 |
| B 单行重报价 | 2 | 3 | 0 |
| 两个同项目标签页 | 2 | 4 | 1 |

删除 B 后，实际终态自检显示「要 3 张图，已生成 3 张，画布上 2 张，缺 1 张」，与三条本机供应商请求一致。`e3d7739` 对照的自检生成数显示为 4。 [最终界面](continue-stale/05-terminal-self-check.png) · [当前请求](continue-stale/evidence.json) · [旧计数](e3d-before-self-check/evidence.json)

方向板物理文件均为 2048×1152。覆盖终稿的六条路径各有 2 次实际 Start、4 个本机生成请求和 1 次上传。上传只含 B 的 21,792 字节，SHA-256 `275beee07000008b37d4174be7d43bb30a0d66129e58e100aa3446b88e32283f`。最终画布替身重下载为 1536×2048。已知未提交的专门用例在获得三张方向板、用户选 B 后结束。 [封面画布](wrong-quote/06-synthetic-cover.png) · [全部用例摘要](SUMMARY.json)

旧候选 `e63579d` 的备用行会错标 B 和 C，B 核价变化后也无法开启只含 B 的独立报价。更早的 `04ce5e3` 在用户选 B 后允许提交 A。测试用步骤预算让 Continue 用例停在回答后，恢复和画布核对使用真实产品接口。复跑脚本分别等待暂停和恢复后的两条真实终态事件。Lovart 冻结记录到三张方向板和待选择。选板后独立封面及恢复是 ComfyArt 补充验收，合成替身用于核查画布和数据路径。 [Lovart 固定归档](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/07-turn2-canvas-overview.png)

Lovart 和 ComfyArt 的同简报历史与替身画布并排展示。 [视觉对照](VISUAL-COMPARISON.md)

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/new-results partial-price-drift
```

Python 依赖来自额外目录时设置 `POSTER_EXTRA_PYTHONPATH`。七条基础用例的模式名与本包目录对应。双标签页用例可用 `./original-page/reproduce.sh` 复跑。脚本校验提交和两棵 Git 树，清理环境并限制环回网络。公开请求里的短时凭证值已清除，命令和客户端关联标识用稳定别名。 [校验清单](SHA256SUMS)
