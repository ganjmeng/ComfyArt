# #911 / #1247 · 外部视觉技能原生回放

精确候选 `6fd4c3dd`，经正常 ZIP 导入、选择技能和 Composer 提交。应用使用默认 32,768 输出上限和完整 56 个工具。模型入口的 `ask_user` 根 schema 已投影为 `additionalProperties`、`properties` 和 `type`。离线 Chromium 回环通过，真实 WaveSpeed GPT-4.1-mini 读技能、查画板及请求两次裁切的三次 POST 均返回 HTTP 200。 [回环核验](offline/proof.json) · [真实工具轨迹](live/native-tool-timeline.json)

两张 320×88、390×107 裁片来自同一只读限定矩形。原始 PNG 匿名下载并逐字节验 SHA-256，外发使用应用派生 JPEG。首个带图片请求同时携带两个 `user` JPEG，供应商返回 HTTP 400，`upstream_error / bad_response`，`param=400`，没有视觉回答。真实请求没有媒体报价、上传或提交。 [公开裁片来源与摘要](public-crops.json) · [精确请求与响应记录](live/provider-http.json) · [失败截图](live/native-imported-skill-inspection.png)

三次成功 LLM POST 的供应商实报费用合计 US$0.0084608。400 请求未返回用量或金额。截图右上是本地媒体夹具显示，账务以机器回执的供应商用量为准。 [账务回执](receipt.json)

实际裁片均显示蓝色笔触从右侧接近文字，并带黄色与橙色点缀。该判断是原件审阅标准。GPT-4.1-mini 尚未在此原生路径给出视觉验收意见。
