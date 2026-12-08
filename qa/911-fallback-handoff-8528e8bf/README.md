# #911 备用文生图的最终提交核价

精确候选 `8528e8bf58d06e58a9fd396e0c8ab5c2beeb9656`，源码树 `f05f0bb8fda55b18695fd67b4ebc332f51291cd1`，前端产物 `190571a405452f902e1489b26d9e9f6ab5fb36f7`。本地 513 项定向、6 项 Chromium 通过，TypeScript 通过，双构建得到同一产物树。 [候选源码](https://github.com/ganjmeng/ComfyArt/commit/8528e8bf58d06e58a9fd396e0c8ab5c2beeb9656) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48049746671) · [机器回执](receipt.json)

单张纯文生图的备用提交携带一次性授权。WaveSpeed 路径用最终供应商 JSON 重新取得 USD 价格。报价后重新核对会话、Stop、租约及当前供应商路由。无精确价、涨价、改用其他模型或路由变更均零提交。进入供应商请求后，缺任务编号仍保留可能计费的状态，旧授权不可重用。

| 原生 Chromium 场景 | 本机结果 |
| --- | --- |
| Flare 17→25 积分，仍低于 50 积分确认线 | 旧组合发送一次，精确候选重新核价后零提交，原生页面提示报价失效 |
| Flare 维持 17 积分 | 一次提交，末端询价 input 与供应商收到的提交 JSON 一致 |
| 取消或明确一张上限 | 零备用提交 |
| 手动启用 Seedream 且排除 Flare | 零浏览器备用请求、零供应商提交 |
| 手动列表为空 | 零浏览器备用请求、零供应商提交 |

回放使用脚本规划器与回环供应商，实际供应商访问和费用均为零。未覆盖带引用图的备用生成、局部编辑、自定义工作流，以及外部 Agent 的精确报价。真实成品质量继续按 #911 的同案对照界定。

以精确源码和已记录 dist 启动 `bash fixture/run.sh <checkout> <output>` 复跑原生用例。该脚本使用工作区的 Chromium 和测试 Python，运行时只允许回环网络。
