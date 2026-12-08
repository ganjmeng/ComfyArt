# #1122 星穹剑姬 · 全身横幅原生试排

用两张既有实付原件重排 2048×1152 横幅。透明角色整体等比放进画板，背景继续用已付开屏的圣殿裁片。三联图从左至右为 Lovart 历史实付横幅、上轮 ComfyArt 近景和本轮 ComfyArt 全身稿。每栏等宽 400 px。 [完整原生 PNG](xingqiong-whole-character-2048x1152.png) · [本轮回执](receipt.json)

![三张真图。左为 Lovart 历史横幅，中为原生近景，右为原生全身稿](lovart-near-crop-whole-character.jpg)

源透明图 927,356 个有内容像素都在裁区内。全身稿人物按 0.54 倍等比放置，角色比近景小约 36%。剑尖离画板底边约 148 px。Chromium 从原生 PNG 暂隐角色再做像素差检测，剑尖测试窗得到通道差峰值 57/255，恢复角色后 PNG 回到原 SHA。两句金色文案在 400 px 下的可见墨迹高 34 和 13 px，可独立编辑。 [布局参数](case.json) · [原生快照](fixture/project-snapshot.json)

![新项目重开后实际 ComfyArt 画布](reopened-whole-character.jpg)

两次独立 Chromium 回放、保存后重开、界面 1× 下载均得到 SHA-256 `4e88894f45b5478e83dfa50cc3cc6c8b1affd6fbe920d334d1be25d2e832388a`。复核两张实付原件的 SHA 重开无变化。原始素材、图层和排版均走通用画布工具。 [回放一](browser-first.xml) · [回放二](browser-second.xml) · [实付透明原件](../1122-xingqiong-real-alpha-3052e0ff/supplier-original.png) · [实付开屏原件](../1122-real-hidream-splash-8a63b236/supplier-original.png)

验收范围是可编辑全身静态排版。对比左图，转身挥剑、斜掠剑光和圣殿纵深仍未达标，横幅整体 HOLD。保留此前近景、可撤泛光试排及取消的供应商报价。零新报价、零供应商提交、零新费用。 [近景回执](../1122-xingqiong-native-banner-study/README.md) · [泛光回执](../1122-native-banner-glow-study/README.md) · [历史 Lovart 原件](../../911/lovart-ai/game-art/originals/turn2-02.png)

## 本机回放

在 `cab4557f` 干净工作树，用本地 Chromium、现有测试依赖和两张原件运行。测试进程网络、浏览器路由均限制在回环。

```sh
bash run.sh /path/to/pinned/ComfyArt \
  ../1122-xingqiong-real-alpha-3052e0ff/supplier-original.png \
  ../1122-real-hidream-splash-8a63b236/supplier-original.png \
  /tmp/xingqiong-full-character-replay
```
