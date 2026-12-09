# KuroBrew · 磨豆机刀盘素材评审

本回放使用两张 ComfyArt 历史实付 PNG。A 保留磨豆机外壳、滚花和字标，B 显示锥形刀盘与螺旋磨齿。测试操作员在本机问答中选择 B 并记录两项理由。Lovart 的冻结场次覆盖双产品锚点、壶主图、磨豆机竖图、温度微距和冲泡场景，最终记录为 `Code ready`。这次只测 ComfyArt 素材评审关口。 [Lovart 冻结记录](https://github.com/ganjmeng/ComfyArt/blob/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website/notes.txt)

| 选项 | 原件 | 尺寸 | SHA-256 |
|---|---|---|---|
| A · Housing detail | [原件](https://github.com/ganjmeng/ComfyArt/blob/9406f447812f1f0cb03c2d38925de81d777a47bf/qa/1149-kurobrew-four-paid-74cbd378/paid/02-grinder-detail.png) | 1920×1920 | `589b5841d0631b580daf91090eefc44087fcda6012eafb3a3fce1a48c5e354cb` |
| B · Exposed burr | [原件](https://github.com/ganjmeng/ComfyArt/blob/3b0fcc33e7039971dc9c496a7374ead6e5cf6382/qa/1149-kurobrew-burr-fcee11d6/paid/02-grinder-burr.png) | 1920×1920 | `ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498` |

原生入口回放从 Personal 导入的 ZIP 开始。ZIP 只含 `SKILL.md` 和文字清单。两个 PNG 通过本机画布上传入口导入。脚本测试 Planner 通过实际 MCP `skill`、`get_canvas`、`ask_user`，浏览器提交选择和理由。全新的 Chromium context 重新打开项目和聊天，复读同一历史决定；夹具从持久化选项和当前画布解析 B，下载本机资产并检查原始 SHA。离线替换控制只在夹具内把 B 的 URL 指向 A 原件，检查夹具拒绝。该控制不证明运行时授权策略，也不衡量真实模型自主审图。范围止于选图重开，无网页交付及供应商操作。

## 复跑

使用 Linux Chromium、现成测试 Python 与 Playwright、Git、C 编译器。`REVIEW_ASSETS_CHECKOUT` 需要保留表中的两个原件及相同 `qa/…` 相对路径。脚本从指定 Git 对象库解出锁定源码和 dist，临时文件默认放 `/dev/shm`，Chromium 和应用的网络限制为 loopback。

```bash
bash fixture/run.sh /path/to/new-output "$PRODUCT_CHECKOUT/.git" "$REVIEW_ASSETS_CHECKOUT"
```

如需指定执行环境，可设置 `KURO_TEST_PYTHON`、`KURO_TEST_PYTHONPATH`、`KURO_CHROMIUM` 或 `KURO_TMP_ROOT`。锁定提交 `f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679`，树 `d5e3ace85cdf2da84a95cdda01882d93d053fec1`，dist `654de56285c3c2e002c545ac6ef3687eec26a50c`。

## 回放结果

Chromium 1/1 通过，见 [浏览器报告](browser.xml) 和 [回执](receipt.json)。

![本机原生卡展示两个实际 PNG，测试操作员选择 B](review-options.jpg)

![全新 Chromium context 从历史中恢复 B 与两项理由](review-reopened.jpg)
