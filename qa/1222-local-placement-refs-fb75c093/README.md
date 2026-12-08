# #1222 Local Agent 双内容参考的确认、复价和缺图回放

精确候选 `fb75c093`。原生 Composer 上传两份合成色样，在 Meta 技能中选择 Feed 4:5 后确认第 2 阶段的 2048×1152 方向板。基线 `15744a2a` 给图编辑报价，却把文生图型号送给图编辑入口，HTTP 400。候选绑定已批准的图编辑模型和两份参考的原始字节与顺序。

![两份内容参考及 75 积分原生审批](chromium/01-local-75-with-two-references.jpg)

| 场景 | 向供应商上传 | 生成提交 | 画布 |
| --- | ---: | ---: | --- |
| Start 前 | 0 | 0 | 等待用户确认 |
| 75 涨至 120 积分 | 2 | 0 | 保留方向板，清除空白生成框 |
| 价格持平或降至 65 积分 | 2 | 各 1 | 询价和生成的 JSON 一致，各交付一张运输测试图 |
| HTTP 503 无任务 ID | 2 | 1 | 零轮询，一个待确认占位和一条诊断 |
| 已审批参考在浏览器发出生成请求前消失 | 0 | 0 | 要求重新报价，保留画框，清除临时生成框 |

![实际载荷复价触发更新提示，画布保留方向板](chromium/02-local-after-start.jpg)

| 缺图基线 `940cd618` | 缺图候选 `fb75c093` |
| --- | --- |
| ![旧提示为备用模型报价失效，占位仍在](missing-file/before.jpg) | ![新提示对应已确认生成，清除空白占位](missing-file/after.jpg) |

定向回环 167 项和原生 Chromium 5 项通过。定向覆盖参考字节、顺序、模式、租约过期和重复使用凭据。实际费用 US$0。范围为同对话已送达的普通内容参考与单张方向板。Base、局部编辑、风格、结构控制、真多张及外部客户端仍按各自路径验收。 [逐项回执](verification.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48073102878)

## 复跑

```bash
bash ordinary-replay/replay.sh /path/to/checkout fb75c0934c80ad09ec3b3d137bad3141246d25fd /path/to/new-output
bash missing-file-replay/replay.sh /path/to/checkout fb75c0934c80ad09ec3b3d137bad3141246d25fd /path/to/missing-output
LOCAL_REQUIRE_REF_CAP=0 bash ordinary-replay/replay.sh /path/to/checkout 15744a2a2fbe32e00062b8517a9ed82fb1bd1f2e /path/to/baseline -k rise
```
