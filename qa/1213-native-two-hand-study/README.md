# 今日续命 · 同源原生双手试画

冻结题目要求 1:1 黑白线稿，完整巨杯、全身小人双手搬同一块方糖，杯高至少三倍，顶部只写「今日续命」。右侧实付原件与原生比例修正均只清楚显示近手。此次在同一个原生比例修正画板上，用三条独立可编辑路径画出远侧衣袖、掌形与指节，让远手从下方托住同一方糖。

![实付原件、比例修正与原生双手试画，同坐标局部见下排](naive-two-hand-before-after.jpg)

在 1024×1024 原生导出及等比例局部中，近手接触方糖正面靠左的角，远手从下方伸出，指尖托住右侧底缘。两处接触可以辨认。远手新线条比原画墨线略平滑，整图缩到手机预览时末端手指仍细。桌面依旧仅由落地短线暗示。此次只验原生握持修订；已付真图的画面 HOLD、Lovart 左侧同案真图及正式验收仍待补。

| 指标 | 验证结果 |
| --- | --- |
| 杯高／人物高 | 实付 388／193 px；两张原生稿 388／121 px，比例约 3.21 |
| 握持改动 | 463 个 RGB 像素，改动外接框 `[325,706,372,729)` |
| 受保护区域 | 标题、杯子、近手均逐像素相同，改动外接框以外为零变化 |
| 保存与复跑 | 两个独立 Chromium 项目回放均通过，重开后 1× 导出逐字节一致 |
| 供应商 | 零请求、零报价、零供应商任务、零新增费用 |

![重开后的 ComfyArt 原生画板](reopened-native-grip.jpg)

[原生 1× PNG](native-grip-study.png) · [结构化回执](receipt.json) · [两次 SHA 核验](repeat-sha.json) · [Chromium 1](chromium-01.xml) · [Chromium 2](chromium-02.xml)

## 冻结源与复验

同一已付原件 SHA-256 为 `7afb9e7d6ebb198c53b552a3db1a0fd77570bb035bd323e0c8b8aee1def0cbf1`。夹具从该原件重建已发布的比例修正三层，先验证基线 PNG 的 SHA-256 `a269ebe3d9febbd6cf84980ebc4fe767aac499fb9bad164bc4d5209079e7caba`，再加入试画。新原生导出 SHA-256 为 `b002e42f30c7279e20577e4260e7e1d9a975fd5e9ea891ecf1c255e9c5fc31c9`。[冻结简报](https://github.com/ganjmeng/ComfyArt/blob/949eb135fd6818bf07f81aa0b8223f306c5afbf7/qa/911-identity-case-inputs/naive-illustration/README.md) · [实付 PNG](https://github.com/ganjmeng/ComfyArt/blob/1e8e4fc48218cca5bc3c6f101aa4158742bb416d/qa/naive-illustration-jin-ri-xu-ming/flare/paid/supplier-original.png) · [原生比例基线](https://github.com/ganjmeng/ComfyArt/blob/5d6d91dcd5bc5f23e311a874d6d395da8cdeadcd/qa/1213-native-paid-scale-repair/native-size-study.png) · [#1213](https://github.com/ganjmeng/ComfyArt/issues/1213)

回放共享构建 `cab4557fec223042f625e2ec28fa5f4b2fe2d815`。画板、裁片和导出使用共享工具。原生路径由 QA 夹具按手绘坐标写入现有编辑器模型，可由路径编辑器再编辑。该轮验证手动原生派生，Agent 自动补画待验。

```bash
NATIVE_QA_PYTHON=/workspace/.comfyart-test/bin/python \
NATIVE_QA_PYTHONPATH=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages \
bash fixture/run.sh /path/to/ComfyArt /path/to/supplier-original.png /tmp/new-naive-grip-run
```
