# #1096 晨屿咖啡 B 案 · 21:9 与手机原生排版

固定官网首页 21:9、仅品牌文字标、按钮「立即尝鲜」的 A/C/A 实答。用已付 ComfyArt 同案方向板的 B 段取现有瓶身和柚瓣，原生排出 2048×878 宽屏稿与 640×800 手机稿。下方对照保留两侧 B 方向在原始方向板的构图，分别来自各自的实付素材，底部是本轮排版样稿。历史会话在方向卡停手，B 只用于本机验证。 [Lovart 付费方向原件](../../911/banner-design-director/lovart/originals/turn2-01.png) · [ComfyArt 实付及瓶标回贴来源](../1096-morning-isle-editable-abc-e66dc498/README.md)

![Lovart 和 ComfyArt 实付 B 方向对照，附本轮 ComfyArt 原生宽屏样稿](stages-and-wide-layout.jpg)

两个画板都独立保留可编辑的双语品牌、主标、副标和按钮文字。照片引用同一个 SHA 为 `da51224d…` 的实付方向板原生副本，从 `[848,796,1568,1540)` 等比放置。两块画板内，文字编辑前后的商品图区域逐像素一致，源板重开后字节相同。

同宽 320 px 下，直接把宽屏画面居中裁为 4:5，会完全丢掉按钮文案，人工标注的瓶身横向范围仅剩 5.71%。独立手机排版保留完整瓶身，标题、副标题、CTA 墨迹高分别为 33、16、15 px。CTA 声明色对比度 14.05:1。 [像素、裁切和回放回执](receipt.json)

![320 px 直接裁切与 320 px 专门手机排版](mobile-center-crop-vs-adapted.jpg)

两次独立 Chromium 回放、编辑 CTA 后恢复、保存重开和界面 1× 下载通过。宽屏 SHA `6239e43a…`，手机 SHA `f692a0de…`。供应商询价、上传、提交与新增费用均为零。Lovart B 的中心叙事、水面逆光和柚片色调与右图存在差异。当前验收覆盖手动原生排版和跨端裁切；双方正式 21:9 模型终稿及默认 Agent 交付待验。 [宽屏原生 PNG](morning-isle-b-wide.png) · [手机原生 PNG](morning-isle-b-mobile.png) · [两次回放](browser-1.xml) · [复跑结果](browser-2.xml)

![ComfyArt 画布重开后可分别编辑两张原生画板](morning-isle-reopened-artboards.jpg)

## 回放

使用干净的 `cab4557fec223042f625e2ec28fa5f4b2fe2d815` checkout、系统 Chromium 和已有仓库测试依赖。进程及浏览器限本机回环。

```sh
bash fixture/run.sh /path/to/ComfyArt /tmp/morning-isle-review \
  ../../911/banner-design-director/lovart/originals/turn2-01.png \
  ../1096-morning-isle-editable-abc-e66dc498/morning-isle-native-1x.png \
  cab4557fec223042f625e2ec28fa5f4b2fe2d815
```

可通过 `MORNING_PYTHON`、`MORNING_EXTRA_PYTHONPATH` 指定现有测试环境。 [排版参数](fixture/layout.json) · [项目快照](fixture/project-snapshot.json)
