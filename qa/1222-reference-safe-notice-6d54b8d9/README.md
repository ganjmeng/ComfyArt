# #1222 缺商品参考图时的原生用户说明

精确候选 `6d54b8d9` 的中英文公开工具行、提示和回复复验。用户从 Composer 上传一张合成 PNG，脚本模型未在生成请求带上必要引用。原生保护在供应商提交前拒绝，零生成、零供应商上传或轮询。旧版公开工具行带入参数和画布引用，候选给出当前语言的用户说明。模型在私有工具结果中仍能看到准确的引用修正和重试约束，向用户说明时使用本地化文案。两轮外部供应商调用及费用均为零。

| 前一候选的公开提示 | 修复后的中文说明 |
| --- | --- |
| ![旧版工具行带出内部参数](baseline/before.png) | ![新版公开工具行与提示](guard/zh.png) |

![新版英文提示](guard/en.png)

精确候选原生中英文两项通过。此前四个涨价再确认分支也在同一候选复跑通过。定向检测保留原先要求，一次无引用调用阻断，一次带正确引用调用可提交。178 项相邻测试通过。 [机器回执](verification.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48078454395)

```bash
LOCAL_REQUIRE_PLANNER_PUBLIC_COPY=1 bash replay.sh /path/to/checkout 6d54b8d99884a57de98dfa781fd8a09a0a2a944e /path/to/new-output
```
