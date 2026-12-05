# #990 Whisper 录音请求验证

在基线 `7630565976baa52c68f38947aa7d24e757430611`，将真实模型请求的音频替换成通过本机 multipart 端点上传的另一段录音，旧测试仍通过。两段 WAV 都是合成音，时长均为 4 秒。[旧测试请求](baseline-alternate-missing-length.json) · [旧测试日志](baseline.log)

提交 `7a515e91c9121932f5db3be424acb78361e74b7d` 核对 mock 实收的一条 Whisper POST，沿该请求的音频 URL 查回上传字节，与用户选择的测试录音比较。没有传时长时应用按 60 秒询价，传入时长时按 4 秒询价，两次模型 POST 都省略 duration。两种正例均通过。各自替换成等长录音后，HTTP 200、固定转写、报价和模型请求次数均相同，新断言发现录音来源不同。[对照后的 HTTP 记录](normalized-wire-comparison.json) · [正例日志](candidate-positive.log) · [反例日志](candidate-negative.log)

这些测试验证应用实际选中的音频和请求字段。转写文本来自 mock，全程本机且费用为零。[所选合成录音](selected.wav) · [等长替换录音](alternate.wav) · [相关测试日志](suite.log)

## 复现

在相应提交的工作树根目录运行。脚本使用共享测试夹具，`GATE=1` 禁止访问外部网络。

- 基线运行 `GATE=1 PYTHONPATH=. python /path/to/publish/whisper_probe.py --baseline --substitute`。
- 修订正例运行 `GATE=1 PYTHONPATH=. python /path/to/publish/whisper_probe.py`。
- 修订反例运行 `GATE=1 PYTHONPATH=. python /path/to/publish/whisper_probe.py --substitute`。两种时长条件应报告音频来源错误，并返回退出码 1。
