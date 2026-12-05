# #990 多视角转 3D 请求验证

旧测试使用内容相同的两张图片，仅确认提交了两个 URL。在基线 `260b298ebb8dd4d6321b041a7ba77d62aa784e29`，本地反例把第二个 URL 替换成第一个，mock 服务实际收到两份相同参考，旧测试仍通过。[基线请求](baseline-duplicated-view.json) · [基线日志](baseline.log)

测试修订提交 `dba098212767fd629bf93165e4832c208c7506f2` 使用四张不同的样图，通过实际 POST URL 找回 mock 上传端点收到的字节，逐一确认前、左、后、右的顺序。反例保持四次视角上传和四项输入，仅在后视图位置重复前视图 URL。mock 任务仍完成，同一个断言能识别后视图缺失。完整 WaveSpeed 测试文件 86 项通过，单独重跑正反例 2 项通过。[完整测试日志](adapter-exact.log) · [正例请求](distinct-views-adapter.json) · [反例请求](duplicated-back-adapter.json)

在同一确切提交，Chromium 从真实画布点击 Multi-view to 3D。画布上的图片故意逆序建立，仍按从左到右的“前、左、后、右”排列转换请求。两轮浏览器发送相同的应用请求，mock 模型 POST 仅在后视图 URL 上不同。两轮均放入一个相同字节的本机合成 GLB 模型，证明仅检查画布是否有结果会遗漏该错误。Chromium 正反例 2 项通过。[画布截图](multiview-canvas.png) · [实际正例](distinct-views.json) · [实际反例](duplicated-back.json) · [Chromium 日志](browser.log)

## 复现

在基线工作树根目录运行 `GATE=1 python /path/to/publish/baseline_probe.py`。在修订工作树根目录运行 `GATE=1 python /path/to/publish/capture_adapter.py`。两条命令均经本机 HTTP，禁止外部套接字地址。

Chromium 复现需已构建的 `dist/`、Playwright 和 Chromium。把 `test_browser_multiview.py` 临时链接为仓库的 `tests/test_qa_990_multiview_probe.py`，在其根目录运行 `GATE=1 python /path/to/publish/local_chromium.py -q -s tests/test_qa_990_multiview_probe.py`。结束后删除临时链接；证据在脚本目录的 `exact/` 中。
