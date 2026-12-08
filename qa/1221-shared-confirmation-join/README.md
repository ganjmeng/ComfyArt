# #1221 与显式确认 · 组合复验

完整共享候选 `be44c45a` 和画布重新报价 Draft `a2e613e` 合成时，WaveSpeed 路由只有一处共同改动。按原逻辑绑定当前用户，同时在一次请求的上下文传递该次确认金额。这使正在等报价的旧点击与另一笔并发请求各自保留自己的上限。

| 分支 | 本机 HTTP 与提交证据 |
| --- | --- |
| 画布旧报价 | 首报 62 积分。价格变为 120 积分后原确认返回 409，未启动编辑。 |
| 画布取消和重新确认 | 取消时编辑数为零；同一工作流确认 120 积分时 HTTP 200，编辑数为一。 |
| 并发画布请求 | 先挂起按 62 积分确认的请求，另一个 120 积分请求提交一次。旧请求继续后仍返回 409；共一笔本机提交。 |
| Agent 显式要求确认 | 10 积分低于 50 积分门槛，仍需 Start。确认前零提交，Start 返回 202，回环桩生成一次。下载像素与回环 PNG 的 SHA 相同。 |

| 原生画布 62 积分 | 涨价后原确认被拒 |
| --- | --- |
| ![原报价](visual/old-visible-quote.jpg) | ![价格变更后等待再次确认](visual/new-price-no-submit.jpg) |

![Agent 的低于门槛显式确认。本机测试媒体。](visual/quote-confirmation.png)

- 完整本地候选 `584491aded8b86468e19c2e0e5a62bc6a75bd99b`，tree `e0467c1d68ca487168a910a1aa11c0757e285c1a`，dist `caeb5fb7cc42ca94de2f8c6a8577ff36f5fb43b0`。250 项定向及 3 项 Chromium 通过，从冻结 lockfile 干净安装重建的源码树和 dist 一致。
- 最小两票组合 `38840472568229235d7ea9d40b530240881e81c6`，tree `482fd436a9639c06902ca265574f12048f2f0599`，沿用 #1221 的 dist `aa7e36ec3e568baee067f2417056814d75397b72`。173 项定向及同 3 项 Chromium 通过。
- 初回用本地依赖副本重建时出现 React 挂载错误。独立在未改源码的 `be44c45a` 复现，临时依赖副本的绝对自链接造成两份 React。仅移除临时副本中的自链接后，已提交 dist 与重建逐文件一致。组合通过使用干净锁定安装。 [独立故障控制](react-dependency-control.json)

使用有精确 Git 对象的两个源码目录、预填 npm 缓存及项目 Python 测试环境。完整运行器使用锁定依赖和回环供应商桩。两条正式 Draft 各自状态保持，完整原版 Gate 仍绑定原独立 `be44c45a`。

```sh
QA_NPM_CACHE=/path/to/npm-cache bash fixture/run.sh /path/to/shared/ComfyArt /path/to/canvas/ComfyArt /tmp/quote-join
bash fixture/run-narrow.sh /path/to/shared/ComfyArt /path/to/canvas/ComfyArt /tmp/quote-no-rebuild
```

[组合机器回执](receipt.json) · [完整定向](targeted.xml) · [原生回放](native.xml) · [本机并发](canvas-concurrent.json) · [原生 Agent 回执](explicit-agent.json)
