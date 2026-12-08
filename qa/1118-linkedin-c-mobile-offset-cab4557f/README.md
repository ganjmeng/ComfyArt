# #1118 Alex Chen C 案 · 同宽偏移裁切

从现有实付 ComfyArt 首板提取同一块科技纹理，重建已经归档的独立 C 预览。只把价值主张分成两行，并将 `Alex Chen` 原生文字层下移 25 px 给第二行留空间。上方 Lovart 图为历史已选 C 真终稿，能看到同样的两行层级，也保留首词重影。下方为两个本机 ComfyArt 预览。右侧实际方向卡仍待选，实付首板及正式成片继续 HOLD。 [#1118](https://github.com/ganjmeng/ComfyArt/pull/1118)

![Lovart 历史 C 真终稿和两张 ComfyArt 同宽左端裁切预览](linkedin-c-offset-comparison.jpg)

沿用上一轮 1584×396 画板和**固定宽度 1332 px** 的裁切压力条件。历史中心窗为 `[126,1458)`，本轮将其起点依次放在 `0` 到 `252`，即同宽窗口所有整数横向起点。每张缩览为 320 px 宽，灰色圆是沿用此前的头像遮挡模拟。这是对现有画板的压力检验，实际 LinkedIn 布局、裁切和发布展示另验。

| 测试 | 原生单行基线 | 原生双行试排 |
| --- | ---: | ---: |
| 1332 px 窗口保留全部文案墨迹 | 157 / 253 | 253 / 253 |
| 保留全字的起点范围 | 96–252 | 0–252 |
| 左端窗口右缘空间（320 px 模拟） | 溢出 23.06 px | 留白 29.55 px |
| 价值主张每行墨迹高度下限（320 px 模拟） | 8.17 px | 8.17 px |

试排用同一原生文字层保留完整句子，文案最右边界由 x=1428 收到 x=1209。两行实际墨迹分别止于 y=192 和 y=238，姓名从 y=258 起，保留 20 px 源图间距。裁切左右极端均保住文字。头像模拟与空白头像矩形保持，左下 118,580 个像素逐像素一致。职位行、实付源图、纹理与渐变、装饰细线全部保持。共 16,272 个像素变化，限于 `[534,158,1428,286)`。

![Chromium 重开后，真实原件旁的 1584×396 原生 C 试排](reopened-direction-c-artboard.jpg)

两次独立 Chromium 回放均先重建基线 SHA-256 `7bea9ef58f7092ec935342ca4c451f407124ac06f32bb8fc154be6548aabb020`。撤回试排恢复同一基线 PNG，再应用恢复同一试排 PNG。重新打开项目并真实 1× 下载，试排两次均为 `69d73c81a79343f196b49985181d26d0452d68546c11b557eaed7471026a4314`，三处文字仍分别可编辑。新报价、供应商调用和费用均为零。 [第一次回执](native-01/receipt.json) · [第二次回执](native-02/receipt.json)

## 冻结素材与复跑

- Lovart 真实历史选择是同一简报下的「方向 C 差异化信号」。最终原始 JPEG 为 4128×1024，SHA-256 `09864ada95a068f99f078902960033a1b975f8b9e68d0c9d6c7d2f8b0c4fc6bb`。 [选择截图](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/linkedin-banner/question-card-2-selected.png) · [Lovart 真终稿](https://github.com/ganjmeng/ComfyArt/blob/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/linkedin-banner/final-original.jpeg)
- ComfyArt 实付是同一简报的 2048×1536 首板，SHA-256 `f1095f429fe8cb6c50491c74c309b4c79dc2cc3a1be609391caeb77b129e5c73`。其中 C 区 `[715,1046,1115,1334)` 是两张原生预览使用的同一纹理。 [实付首板](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png) · [上轮中心裁切和职位行字号证据](https://github.com/ganjmeng/ComfyArt/tree/72984408fc6e876cfc98968977476ef7ebb35afd/qa/1118-linkedin-c-mobile-readability)

使用 `cab4557f` 应用检出与对应前端 `bfb5aa1f`，以及系统 Chromium、编译器、Python 测试依赖和 Noto Sans CJK 字体。运行进程限本机回环，夹具从保存的付费源图重建两个 PNG。可用 `ALEX_PYTHON`、`ALEX_TEST_PYTHONPATH` 和 `ALEX_CHROMIUM` 选择本机已有依赖。

```bash
left=/records/911/lovart-ai/linkedin-banner
paid=/records/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png
output=/tmp/alex-c-mobile-offset-replay
ALEX_PAID_ORIGINAL="$paid" ALEX_LOVART_ARCHIVE="$left" \
  bash run.sh "$output" /path/to/cab4557f/ComfyArt
python3 -B compare_crops.py "$left/final-original.jpeg" \
  "$output/direction-c-mobile-baseline.png" "$output/direction-c-native-preview.png" \
  "$output/receipt.json" /tmp/linkedin-c-offset-comparison.jpg
```
