# #990 用户比例测试的独立尺寸期望

提交 `49e141ea11e732528092968bf294825ed3bb3221`，直接基于 `4037eff3a5c6228a5832c6358c4e37e865ebb8c0`。仅修改 `tests/test_skill_e2e_994_user_ratio.py`。

旧用例从生产比例表读取预期宽高。将该表及其在实际路径中使用的副本同时从 1638×2048 改成 819×1024，原用例仍通过。真实本机 Flare Edit POST 保留 4:5，实际提交档位降为 1k，浏览器仍成功放置一张新图。 [旧用例请求记录](baseline-pixels.json)

新用例用写明的尺寸和默认比例验证 MCP 参数。实际请求如果带像素，则检查具体宽高；如果只带比例与分辨率档位，则检查其 2k 档位。两条新断言都能识别保留 4:5 的降档。正负例的模型、提示词、参考图路径和提交张数一致。

- 正例实际请求 4:5、2k，画布本机模拟图片 1638×2048。 [请求与解码数据](approved-provider-and-canvas.json) · [真实画布尺寸标签](approved-canvas-label.png)
- 负例实际请求 4:5、1k，画布本机模拟图片 819×1024。 [请求与解码数据](lower-pixels-provider-and-canvas.json) · [真实画布尺寸标签](lower-pixels-canvas-label.png)

11 项定向 Chromium 测试通过，最终提交上的两例证据重跑也通过。截图与解码尺寸只反映本机 mock 输出。
