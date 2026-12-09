# #911 / #1248 / #1249 · 外部技能双裁片真实视觉回放

精确源码 `4979982438716ca0af63fd257061ecaa30d119e0`，tree `b4918bd4a1617a19e22850bf54dacd48c2b7a636`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。正常 ZIP 导入和 Composer 提交。用户测试简报提供同一可编辑画板的运行时 ID、两组完整裁切参数和视觉问题。颜色、方向及画面答案均未写入模型提示。 [Composer 记录](live/composer-skill-receipt.json) · [本次导入 ZIP](fixture/mobile-artboard-inspection.zip)

真实 WaveSpeed GPT-4.1-mini 三次 POST 均 HTTP 200，沿用默认 32,768 上限及完整 56 个工具。模型读取技能后在同一批调用两个 `view_canvas`。原生工具依次返回 320×88 和 390×107 PNG，与已公开的固定裁片逐字节相同。最终请求中两个原工具 ID 紧邻 assistant 对应顺序，随后是两条各含一个 JPEG 的 user 消息。 [公开裁片及摘要](public-crops.json) · [原生工具](live/native-tool-timeline.json) · [真实请求](live/provider-http.json)

真实模型对每个宽度分别指出蓝色笔触从右侧接近文字，并指出橙色及桃色点缀，符合两张原件。回答分标题和要点，长于要求的每个宽度一行。原始 Chromium JUnit 在单行解析器上标记失败。已保留原始回执，并离线复核同一真实答复。修正解析器后的凭证无关 Chromium 回环通过。 [真实回答](live/agent-answer.json) · [原始 JUnit](live/browser.xml) · [离线语义复核](live/answer-offline-verification.json) · [回环 JUnit](offline/browser.xml)

![真实模型检查两张画板裁片后给出的回答](live/native-imported-skill-inspection.png)

本次恢复回放的供应商实报费用合计 US$0.0089600，媒体报价、上传、生成均为零，画布状态未改动。此前同提交的第一次分组回放发生夹具拦截，供应商实报 US$0.0032008；这笔已单独留档。 [核验和费用总表](receipt.json) · [第一次失败](first-grouped-attempt/browser.xml)

## 离线复跑

检出上方精确提交，安装仓库测试依赖与 Chromium，使用已经验证的 #911 原件归档。本地使用无供应商凭证的脚本回环。已保存真实回应，无需付费复跑来复核颜色和方向。

```sh
YTBANNER_EXPECT_SCHEMA_PROJECTION=1 YTBANNER_OFFLINE=1 \
  bash fixture/run.sh /path/to/ComfyArt /path/to/new-proof /path/to/verified-archive
```
