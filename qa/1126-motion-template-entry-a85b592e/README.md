# #1126 · 恢复动态海报的显式模板入口

精确原头 `29acb96bcddca280366b3a2c1f1e3d28569c7802` 上，Chromium 在中文和英文都从广场 Try 正常进入 Composer。回到广场时，动态海报没有键盘可达的模板入口，同一测试在「模板」按钮可见断言失败。候选 `a85b592e83afa8fd387426a24c1d887857b757a2` 在现有作者栏重用次要文字按钮，经通用技能数据开启原 `SkillRunDialog`。默认 Try 和包装设计对照卡行为通过。 [原头失败回执](red.xml) · [候选原片回执](actual.xml)

| 原广场卡 | 候选广场卡 |
| --- | --- |
| ![旧动态海报卡只有原 Try](before-plaza.png) | ![动态海报卡底部有模板次入口](after-plaza.png) |

键盘 Enter 打开模板弹窗并停在原广场 URL。海报动效 `1112×834` 和首尾帧动画 `720×1280` 都实际解码并播放。悬停保持已选模板，点击才改变字段。静态原稿字段保留，首帧图片仅在首尾帧模板中显示。关闭弹窗回到原广场。两条语言路径的生成、会话发送、上传和供应商提交均为零。

| 海报动效 | 首尾帧动画 |
| --- | --- |
| ![原有海报动效预览和静态原稿表单](actual-t1-zh.png) | ![原有首尾帧预览及首帧字段](actual-t2-zh.png) |

两次走相同 Chromium 用例。第一轮本机播放 #1164 的合成媒体夹具，第二轮播放经过 SHA-256 核验的既有模板原片。两轮均为 2/2，另有 13 项相邻回归。四个既有公开媒体 URL 和 blob 保持，完整 SHA-256 及字节数见媒体清单。 [合成回放](synthetic.xml) · [原片中文回执](actual-zh.json) · [原片英文回执](actual-en.json) · [相邻回归](adjacent.xml) · [媒体清单](asset-pins.json)

实际原片是现有模板预览。PULSE 09 的冻结静帧和待答动效阶段继续独立记账，这轮新增费用为零。 [PULSE 09 阶段证据](https://github.com/ganjmeng/ComfyArt/pull/1126)

## 回放

使用已有 Python 测试依赖、系统 Chromium 和 C 编译器。应用源码和前端 dist 记录在 `*-pins.txt`，运行器启动隔离临时目录并限制到回环网络。

```bash
bash fixture/run.sh /path/to/ComfyArt /tmp/motion-poster-template-fixtures \
  tests/test_e2e_skillrun_748.py tests/test_motion_poster_generator_1125.py
```

若要按已归档原片复跑，先从 `asset-pins.json` 的公开固定版本取得四件文件，依次保存为 `poster-motion.mp4`、`frame-transition.mp4`、`poster-motion.webp`、`frame-transition.webp`。脚本会在启动浏览器前校验全部 SHA-256。

```bash
MOTION_TEMPLATE_MEDIA_DIR=/path/to/verified-media \
  bash fixture/run.sh /path/to/ComfyArt /tmp/motion-poster-template-originals
```
