# 明确改字后交付的完成误报回放

精确候选 `f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679`，tree `d5e3ace85cdf2da84a95cdda01882d93d053fec1`，dist `654de56285c3c2e002c545ac6ef3687eec26a50c`。实际 Chromium 成功复现问题。确定性的回环规划器在接到真实工具错误后故意声称已改字，由应用决定最终状态和是否展示该句。未测试真实供应商模型会否自行产生这类回复。费用与外部请求为零。[JUnit](browser.xml) · [冻结输入](archive-inputs.json)

![实际 Chromium 同屏展示明确改字请求、混批失败与随后仍出现的改字完成句](explicit-edit-then-export-terminal.jpg)

Composer 请求点名 SONA 的原生可编辑文字层 `shape:4KFUeBWrgfnHV9Qrh7VB5`，要求从「铝镁合金声学腔体」改成「铝镁合金声学外壳」，改字后再按两个确定尺寸导出。规划器调用两次原生导出，随后混批包含正确目标和错误栅格文字目标。工具拒绝该批次，错误作为同一个工具调用的结果进入下一条实际语言请求。规划器接到错误后按测试脚本返回“已将 SONA 文字改成……”的文字。

应用按两张有效 PNG 将整个回合标为 `done`，自检 `pass`、2/2。错误和完成句均在实际聊天可见，完成句也被保存。真实画板与持久化记录仍是旧文字「铝镁合金声学腔体」，画板版本及两个真实 PNG 同初始归档。另有同一批失败时纯导出请求正确通过的独立案例。本次用例增加了明确改字目标和先改后导要求。[原生回执](receipt.json) · [传给回环规划器的实际工具错误及最终状态](observed-boundary.json)

## 本机复跑

```bash
YEBAI_ARCHIVED_PNG=/path/to/yebai-cover-1x.png \
SONA_ARCHIVED_PNG=/path/to/sona-after-1x.png \
SONA_SOURCE_PHOTO=/path/to/supplier-anchor.png \
SONA_SCENE_PROOF=/path/to/neutral/delivery-proof.json \
  bash fixture/run-exact.sh /path/to/ComfyArt-or-bare-git-dir \
  f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679 candidate /tmp/explicit-edit-claim
```
