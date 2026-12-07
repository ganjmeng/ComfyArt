# #1122 星穹剑姬本地主干移植

- 历史 Draft `33e470db444740599e24b03d94db38f1d298da3d`。
- 主干 `9db927553255a86a232e4efd698da977db7cac9e`。
- 本地候选 `de4b250b9f9e3bba9b2f5f863f39015efec63638`，源码树 `d8d6dc056de238f1043e0f7638a709a526e3a433`，前端树 `67b4201d3b6ab1fc72daf591f1621183fb3db052`。候选直接以主干为父提交。

浅克隆的主干祖先链在 `75bbb052` 截断。Draft 的合并提交 `e2b1b9e0` 明确以 `fde80194` 为当时对齐的主干父提交，因此以 `fde80194` → Draft 片段作为可复查的作用域，对真实主干做三方应用。该比较排除旧生成包后显示 6 个冲突文件。实际历史同步关系可在具备完整对象的 Git 仓库另行核验。

| 冲突文件 | 处理 |
| --- | --- |
| `api/mcp_tools/canvas.py` | 保留主干目录预热和未验证比例状态，并保留 Draft 在目录不可用时拒绝缺宽高的精确尺寸请求。工具说明去掉过时的游戏 UI 固定宽高。 |
| `bot/skill_output.py` | 保留高级网站行及其比例注册，并加入 `game-art` 的独立声明式比例行。 |
| `src/skills.ts` | 复用主干已有 TypeScript 输出字段。移植 #32 风格说明、立绘锚点及参考图派生流程。 |
| `tests/test_994_ratio_audit.py` | 保持包含高级网站变更后的主干计数。 |
| `tests/test_clothing_swap_911.py` | 保留主干现有保护集合，只排除另有定向测试的 `game-art`。 |
| `tests/test_product_packaging_flow.py` | 重新计算组合后源码和英文名称的字节锁，保留主干 Usage 翻译断言。 |

前端通过项目 `npm run build` 从候选源码重建，包含 TypeScript 类型检查。老 Draft 的 dist 没有迁入。定向 Python 回归 262 项通过，覆盖 #32、#1144 已确认图片重试、#1148 画面标识路由、#1123 高级网站、原有人像及尺寸能力。既有 Auto 仓库 E2E 2 项和冻结简报原生回放 4 项通过。[构建日志](build.log.gz) · [定向 JUnit](targeted-unit.xml) · [既有 E2E](targeted-e2e.xml) · [原生回放](native-01/browser.xml)

本地候选保留 #32 的两阶段确认和共用原图引用约束。后续开屏/横幅的原锚点引用仍由 Skill 指令以及共享确认行匹配约束。持久化锚点消费者、真实透明素材质量和完整三件交付仍待验证。本地候选需要按其精确提交重新评审，既有历史签字仅说明对应旧提交的结果。

浏览器夹具复用 `/workspace/scratch/comfyart-1122-native-anchor` 的原生测试，`exact-fixture/CASE.json` 仅重绑本候选的头、源码树和前端树。环境和网络限制保持相同，仅用回环报价和带标识的几何合成图。

```bash
GAME_LOOPBACK_SOURCE=/path/to/existing/loopback.c \
GAME_TEST_PYTHON=/path/to/venv/bin/python \
bash exact-fixture/run.sh /path/to/pinned/ComfyArt /path/to/fresh/output
```

## 叠加共享报价修复的组合候选

组合精确提交 `b65e1cdf74c591e20d7065e2e518e860c93dbcd5`，源码树 `9018d52bfb505c35a979bb6119c8f0ec8df42e98`，前端树 `67b4201d3b6ab1fc72daf591f1621183fb3db052`。它以 `de4b250b` 为父提交，原样应用已独立核验的 `exact-refusal-quote-33e.patch`。该补丁只更新共享报价拒绝与定向 Python 测试，因此复用同一重建后的 dist。

- **显式 Sunburst。** 默认 $0.50 确认阈值下，结构化精确尺寸拒绝贯穿报价和执行预检。模型无法以指定像素提交，实际原生回放有 0 次询价、0 个可付费确认、0 次浏览器生成、0 个供应商任务。当前 UI 仍显示通用已取消标记，精确拒绝原因保存在共享工具返回与回执。[原生拒绝截图](combined-native-01/sunburst-blocked-refusal/02-refused-no-price-or-submit.jpg) · [结构化回执](combined-native-01/sunburst-blocked-refusal/receipt.json)
- **Auto 保留原有成功路径。** 同一冻结选择 A / ABC / A 下，Qwen 报价和提交 `size=1366*2048`。取消无任务。模拟开始仅一次回环任务，落下一张 RGBA 合成图。派生两款保持待办，未发生新支出。[合成落板截图](combined-native-01/auto-exact-start/03-synthetic-anchor-only.jpg) · [原生 JUnit](combined-native-01/browser.xml)

组合候选的 419 项定向回归和 3 项原生 Chromium 通过。组合回放可使用同一命令，将 `exact-fixture/run.sh` 替换为 `combined-fixture/run.sh` 并指向组合候选检出。测试回执和复跑输入的校验值在 `SHA256SUMS`。[组合定向 JUnit](combined-unit-with-node.xml)
