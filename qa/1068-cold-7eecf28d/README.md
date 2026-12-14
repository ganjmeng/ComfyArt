# #1068 咸奶油冰拿铁 · #911 / #1226

**冷开通过。180 宽分票，1000 宽两票 Lovart。ComfyArt 的实际尺寸通过比例检查，未精确匹配 1536×2048。** 本次不新增签收，不更改历史结论。

[两侧原件、选项与历史签收范围](../1069-rednote-cover-originals/README.md) · [冻结任务](https://github.com/ganjmeng/ComfyArt/issues/1068)。两侧无实拍参考，均选择 3:4 分层微距，分别确认了不同的文案。比较涵盖文案与画面，不能单独归因于模型。

> 为我的一篇原创小红书图文笔记《20分钟做出咖啡馆同款咸奶油冰拿铁，低成本宅家复刻配方》设计高点击封面图：主打通透冰感与浓密奶油分层对比，面向喜欢居家自制饮品的年轻上班族，目前无现成实拍图。

ComfyArt | Lovart
---|---
![深色标题与透明冰块](../pr1069-70360897/ws_42b79c551c43_0.png) | ![白色标题与奶咖交融纹理](../../911/rednote-cover-maker-lovart/original-cover-1536x2048.png)

## 两轮独立 Astra 换序盲检

按宽等比缩放去元数据。两轮先判 180，再看 1000。两档均能读清两版文字。180 均选第二张，不能确定胜者。1000 均选 Lovart。无线上点击率数据。

- ComfyArt 的大块冰和杯壁凝水清楚，深字浅底在小图中突出。两轮都认为下层偏透，容易读成冰美式或冷萃。下一版保留杯口冰块，强化下层牛奶向咖啡扩散的纹理，仍留深色区。
- Lovart 的奶油峰、奶咖过渡和居家道具更能说明配方，冰块容易被遮。副标题保留制作时间，ComfyArt 选择的「分层绝了」没传达复刻价值。若重新开放文案选择，可对照「20分钟在家复刻」。不替换已经确认的文案。

## 冷开与尺寸

应用 7eecf28d。原件取自 review-assets 894a2cfb。分别导入工作台并重启 Chromium，服务保持运行，ComfyUI 使用测试宿主。未恢复历史会话或重跑付费生成。两例下载与各自源文件字节一致，图层 1× PNG 导出前后字节一致，解码后 RGBA 与各自原件一致。Sol 独立复核。

| 来源 | 下载和导出 | 相对 3:4 偏差 | 比例与长边 | 精确像素 |
|---|---|---:|---|---|
| Lovart | 1536×2048 | 0 | 通过 | 匹配 |
| ComfyArt | 1664×2224 | 1/417 ≈ 0.240% | 通过 | 不匹配 |

共享 size_notice 对两图都不提示。若按宽等比缩放 ComfyArt 至 1536，理论高度为 2052.92，居中铺满 2048 需上下各裁约 2.46 目标像素。本次未裁切。精确尺寸要求仍需单独验收。

## 复跑

在此目录复用[既有测试环境](../1086-cold-2b7bcb1f/README.md)。REPO 为干净应用检出、ASSETS 为 review-assets 根目录、OUT 为全新输出目录，均用绝对路径。size_audit.py 可传其他来源清单和目标宽高。

```sh
cp -R ../1086-cold-2b7bcb1f/fixture ./fixture
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT"
python fixture/check.py "$ASSETS" "$OUT" > "$OUT/verified.json"
PYTHONPATH="$REPO/tests" python size_audit.py "$ASSETS" sources.json 1536 2048 > "$OUT/size.json"
diff size.json "$OUT/size.json"
```
