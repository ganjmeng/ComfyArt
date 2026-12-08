# #1044 画布直接确认的过期报价

主干 `9db92755` 从本机价格接口显示 US$0.75。缓存到期后，同一请求变成 US$1.20。带旧金额的确认返回 200 并交给模拟供应商任务 `ws:task1`。降到 US$0.65 的对照通过。 [主干红例](baseline/unit.xml)

候选 `1b57cff1e35609f3193373984ab4444c816b4517`，tree `2f0492ebaeacb5dc3b23457b5301181b2641620d`，dist `aa7e36ec3e568baee067f2417056814d75397b72`。画布弹窗把显示的精确金额带回 HTTP。实际 WaveSpeed 提交路径以原模型路由和分镜总价重核，涨价或精确报价缺失时在上传和提交前回 409。用已有确认弹窗显示更新的费用。 [161 项 API、Provider Admin、UI 报价回归](candidate/unit.xml)

| 初次报价 | 旧报价过期后按一次确认 |
| --- | --- |
| ![原生画布确认显示 62 积分](browser/approve/old-visible-quote.jpg) | ![原生画布显示 120 积分和尚未提交](browser/approve/new-price-no-submit.jpg) |

两条原生 Chromium 用例核对了第一次点击后零编辑提交。取消新版报价时仍零提交，重新确认 120 积分后提交一次。Backend 另验了目录型自定义模型、低价复核和未改变的两镜分镜精确合计。截图是回环报价夹具，项目内没有真实供应商请求、付费或生成。 [取消回执](browser/decline/requote-receipt.json) · [确认回执](browser/approve/requote-receipt.json) · [原生回放](candidate/browser.xml)

## 回放

干净候选工作树和该提交的 dist，已安装的仓库 Python/Node 依赖、系统 Chromium 与 C 编译器。

```bash
bash harness/run.sh /path/to/ComfyArt /tmp/1044-native-replay
```

可设 `COMFYART_QA_PYTHON`、`COMFYART_QA_CHROMIUM`、`COMFYART_QA_PYTHONPATH` 选择现有环境。运行器清空环境并限制到本机回环。[差分里的两个回测用例](harness/regression-tests.patch)
