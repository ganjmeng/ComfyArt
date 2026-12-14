# #1106 包装整套复验 · #1403 保留 Draft

同参考、同简报的两套历史原件，八张均通过冷开下载与导出。两位 6.3 Astra 在两档尺寸下均优选 Lovart 整套。两套在「能否对应同一套实物」这一项均未通过。未验证新版生成。

[简报](../../911/lovart-ai/product-to-packaging/input/msg.txt) · [商品](../../911/lovart-ai/product-to-packaging/input/product-input.jpg) · [历史回执](../1106-real-packaging-58d82ac9/receipt.json) · [哈希](sources.json) · [选票](votes.json) · [导出回执](receipt.json)

## 逐件配对

[Lovart 记录](../../911/lovart-ai/product-to-packaging/notes.txt) 未注明后三个下载地址与视图的一一对应。下表按实际画面确认。参考图哈希和「用这张产品图做一套包装。」均匹配。Lovart 选 A/A/A，ComfyArt 手填品类、配色选 A、范围选 A/B/C。含义均为 30ml 滴管护肤油、琥珀棕和暖米白、外盒瓶标内托。ComfyArt 实付原件来自 58d82ac9。

用途 | Lovart | ComfyArt
---|---|---
主视觉 | ![01](../../911/lovart-ai/product-to-packaging/result-01.png) | ![主视觉](../1106-real-packaging-58d82ac9/anchor-original.png)
外盒 | ![03](../../911/lovart-ai/product-to-packaging/result-03.png) | ![外盒](../1106-real-packaging-58d82ac9/outer-box-original.png)
瓶标 | ![04](../../911/lovart-ai/product-to-packaging/result-04.png) | ![瓶标](../1106-real-packaging-58d82ac9/label-original.png)
开箱 | ![02](../../911/lovart-ai/product-to-packaging/result-02.png) | ![内托](../1106-real-packaging-58d82ac9/inner-tray-original.png)

## 双档整套盲评

两名独立评审看匿名成套图片，顺序相反，先锁 320 宽再看 1000 宽。各自单投整套，勿按单件票数推算。

宽度 | 主视觉 | 外盒 | 瓶标 | 开箱 | 整套
---|---|---|---|---|---
320 | Lovart 2 | 各 1 | 各 1 | Lovart 2 | Lovart 2
1000 | Lovart 2 | Lovart 2 | 各 1 | Lovart 2 | Lovart 2

- Lovart 保留原照的车木台和投影。叶纹、色带、纸浆凹槽连成一套。ComfyArt 瓶标跨图更稳定，中文易读，但开箱时空白盖与卡片缺少前图的识别元素。
- 两人均发现两套的窄立盒与宽开箱结构难以对应。ComfyArt 主图盒正面缺少外盒视图的 30ml。Lovart 标签特写多出棕底，盒背与瓶标用量、成分不一致。
- 下一轮从同一正面追踪容量、字标和侧面图案，检查内托能否装进所示盒体。若确有两层盒子，应明确展示套装关系。缺失的配方和用法留待提供。

## 可复验范围

应用 [03d61f85](pin.json)，素材取自 review-assets 783bf7e6。每件单独导入，保存后新启 Chromium，服务保持运行，ComfyUI 宿主为替身。8 例通过，6.2 Sol 独立复算。重开灯箱下载与源字节相同。1× 导出重开前后字节相同，对源逐像素 RGBA 相同。未测八件共存、历史会话恢复或线上生成。无新增付费。

按[环境说明](../1086-cold-2b7bcb1f/README.md) 在本目录复跑，另需 ImageMagick convert。REPO 和 ASSETS 分别为干净应用与素材根目录，VIEWS 和 OUT 为两个尚不存在的目录，均使用绝对路径。

```sh
cp -R ../1086-cold-2b7bcb1f/fixture ./fixture
python prepare.py "$ASSETS" "$VIEWS"
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT"
python verify.py "$ASSETS" "$OUT" > "$OUT/verified.json"
diff receipt.json "$OUT/verified.json"
```
