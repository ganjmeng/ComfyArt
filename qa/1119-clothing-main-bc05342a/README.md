# #39 换装当前主干候选核对

候选 `bc05342afd1ae6244f939069e6e6034c3d0dd5ac` 的第一父提交是 #1119 草稿 `bded93d5aaaa010b87b368dc73a3e039fdce8791`，第二父提交是主干 `9db927553255a86a232e4efd698da977db7cac9e`。源码树 `2399390a4bdba4bd4701654d9a2ec4b5f412f359`，dist 树 `6f2e4a1d2b6e27b4fa31f18a016f00dc2cbc5319`。

两个精确提交各通过一条原生 Chromium 流程。由广场直入，先上传人物，再上传衣服。一张零预选问询卡，一行报价，Start 一次返回 202。实际本机 HTTP 请求中只有一次 Sunburst Edit 模拟提交，模型收到按序的双参考图原字节，参数为 3:4 和 2K。原生画布下载 1664×2224 PNG 与冻结实付原件 SHA-256 相同。两次均为冻结规划与供应商回环回放，新增支出 US$0。正式角色签收、候选原版全量门禁和当前版本真实供应商出图待验。 [脱敏回执](receipt.json) · [历史原件和账务](https://github.com/ganjmeng/ComfyArt/tree/898ed4556a8e42519add0bbcc9f147b41de8dcb4/911/ours/clothing-swap/main-88cbd358)

![原生问询](01-intake.png)
![原生报价](02-quote.png)
![原生画布](03-canvas.png)

## 验证与复跑

- 使用 Node v24.22.3、npm 11.19.1 和仓库锁定的 Vite 8.3.4。锁文件及已安装包版本/完整性字段匹配。依赖在独立临时目录内，移除从原缓存复制来的 `node_modules/node_modules` 外部自指链接后，`tsc --noEmit` 通过，两次 `vite build` 的产物逐字节一致。完整 `git diff 9db9275 bc05342a --check` 通过。
- 空环境、回环网络限制和既有依赖下运行 `pytest -q -p no:cacheprovider --tb=short tests/test_clothing_swap_911.py tests/test_ai_model_ask_911.py tests/test_skill_output_982.py tests/test_agent_plan_ratio_scope.py tests/test_product_packaging_flow.py tests/test_quote_resubmit_1144.py`，896 项通过。换装按声明跟随人物图，显式用户尺寸优先。换人仍沿用原无占位尺寸路径。
- 两次 Chromium 使用同一 [冻结 `fixture/run.sh`](https://github.com/ganjmeng/ComfyArt/tree/898ed4556a8e42519add0bbcc9f147b41de8dcb4/qa/clothing-swap-native-bded93d5/fixture) 和同一组输入。在独立夹具副本的 `pins.json` 中填入回执对应的 `head`、`tree` 和 `dist` 即可复跑。两个付费历史成品继续沿用已归档原件。

[当前候选原版完整门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47800933044)
