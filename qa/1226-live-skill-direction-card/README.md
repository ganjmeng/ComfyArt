# MCoT 真实模型方向卡回归

在普通 Composer 导入外部 ZIP 并提交同一简报。选择卡必须显示两套相互独立的构图方向。点击第二项并提交后，检查原生回答气泡和 HTTP 202，核对已记录的选项 ID。测试只允许本地请求与 WaveSpeed 模型端点；照片和媒体任务在这一步保持零。

基线 `fec8dac6434bdf1607305ec0dc539ec96534f851` 用相同外部 Skill 和请求时，模型多次缺失选择项，问询未生成，循环安全暂停。候选 `402ac6047cd36610b4da86d0a5d30dbc038a69c5` 的选择卡在真实模型读取外部技能后渲染，两套候选的构图、照片处理和文案层级均可对照。第二次独立运行验证了点击和提交。

在 Linux 检出对应的干净版本，安装仓库测试依赖和系统 Chromium。下载本目录，并从 [同源首屏回放](https://github.com/ganjmeng/ComfyArt/tree/fcbff63e47592136ec62957f972059f3b20f7c14/qa/1226-sona-same-source-editable-and-gradient/replay) 取得 `loopback_fixture.py`。准备仅本地可读的 WaveSpeed 绑定文件，含 `WAVESPEED_API_KEY`，测试只向配置的官方模型地址发送该绑定。

```bash
export SONA_EXPECTED_HEAD=402ac6047cd36610b4da86d0a5d30dbc038a69c5
export SONA_TEST_FIXTURE=/path/to/canvas-replay-fixtures
bash run.sh /path/to/ComfyArt /path/to/new-output /path/to/private-binding.env
```

输出包括真实方向卡截图、供应商费用收据、回答结果和 JUnit 报告。外部 ZIP 的简报和指令由测试生成，真实模型提供方向文本。两套方向的成品画板另行验收。[回放摘要](receipt.json)
