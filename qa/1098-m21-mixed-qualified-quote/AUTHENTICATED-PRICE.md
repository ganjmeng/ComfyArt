# M21 万相视频与图引用的官方询价

WaveSpeed 账户在仅调用官方 Price Calculator 和余额读接口时，针对同一公开 M21 源视频分别报价，添加 0、1、2 张已冻结 PNG。三个请求均为 Wan 3.0 R2V、720p、5 秒、1:1、`generate_audio:false`。返回 HTTP 200、业务 200，列价为 US$1.10、折后为 US$0.99。钱包差额 US$0.00000，上传和生成任务均为零。

![主角色顺序控制](controls/primary-control.png)
![辅助角色顺序控制](controls/corroborating-control.png)

两幅图是项目原创几何顺序控制。它们只用于核价和测试引用顺序。Lovart 可见计划的两张内置参考、同案实际成片、质量及最终音轨仍按既有范围独立核对。官方结果只证明该条件下可计价。未来正式提交前仍需用真实上传负载重新询价，由报价上限决定能否提交。

[原始价格字段与来源散列](official-read.json) · [可复跑询价脚本](price_matrix.py) · [WaveSpeed Price Calculator](https://wavespeed.ai/docs/pricing-api.md)
