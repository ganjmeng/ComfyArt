# #1113 白墙模特 · 02、03 原件复验

[草稿 #1405](https://github.com/ganjmeng/ComfyArt/pull/1405) 头 22a07be4。**两轮都选我方 02，03 分票。按已记录的镜头计划，两个镜头均未通过。** 未改变审阅包选图，未新增付费或签收。

> 用这张模特图，同一场景做一组不同姿势的电商图。

[原照及 Lovart 原件](../1117-pose-originals/README.md) · [同源四槽](../1117-pose-fission-paid-8cde3ad3/README.md) · [03 第一次补拍](../1117-pose-fission-replace-03-8cde3ad3/README.md) · [第二次补拍的机位判据](../1117-pose-fission-viewpoint-2bbc0043/REVIEW.md)

两侧沿用 1776×2368 原照和同一首轮简报。补拍调整了指令。以下基于完整供应商 PNG，没有用画布裁切图代替。02 的原执行版本为 8cde3ad3。03 审阅包取第一次补拍 093c42f2，后续机位复测 fff268ea 来自 2bbc0043。两次补拍都不代表当前草稿重新生成。

![同源四镜头首轮](../1117-pose-fission-paid-8cde3ad3/comparison.jpg)

![03 的 Lovart、机位复测和第一次补拍](../1117-pose-fission-viewpoint-2bbc0043/comparison-viewpoint.jpg)

## 盲评

两名 6.3 Astra 独立评审。原照宽 900，候选去元数据后按宽 240、900 各看一轮，第二人倒序。两档首选一致。03 中我方提供三张候选，记录逐张偏好，不按平台合并票数。

| 镜头和原件 | 两档各自的首选票数 | 未达项 |
|---|---:|---|
| 02 我方 | 2 | 靠柱、交手自然，裤腿仅到膝附近，缺小腿中段，继续裁切无法修复 |
| 02 Lovart | 0 | 全身露鞋，柱体缺失 |
| 03 我方首拍 | 0 | 全身露鞋，俯视依据不足 |
| 03 我方第一次补拍 | 1 | 前跨可辨，手臂近垂直，取景已过膝，俯视依据不足 |
| 03 我方机位复测 | 0 | 俯视感最强，但双手插袋，裤腿过膝 |
| 03 Lovart | 1 | 步态有优势，全身露鞋，俯视依据不足 |

03 需在同一张原件中看到双膝出框、自然前跨和摆臂，以及肩顶或场景透视等支持微俯的线索。不能把不同版本的优点合计为通过。

## 浏览器冷开

在 main 7eecf28d 导入既有原件。重启 Chromium，保留本地服务，ComfyUI 使用测试宿主。覆盖单图导入和保存，不代表恢复线上生成、整套四板或草稿端到端。

| 来源 | 入口 | 灯箱下载 | 图层 1× PNG |
|---|---|---|---|
| ComfyArt 四张 | 画布插入 | 1792×2400，逐字节匹配 | 1792×2400，RGBA 与源相同 |
| Lovart 两张 | Reference 上传后「放到画布」 | 3584×4800，逐字节匹配 | 400×535，按图层尺寸导出 |

两张 Lovart PNG 均超过 17 MiB。直接插入未成功，复测核实 tldraw 的 10 MB 提示和空画布，再走 Reference。该入口默认放置宽 400 的图层。需要原件请使用灯箱下载。六张图各自的 1× 导出在重开前后字节一致。没有更改应用上传限制。

## 复跑

在此目录，REPO 为干净的应用检出，ASSETS 为 review-assets 根目录，OUT 为全新结果目录，均用绝对路径。沿用[回放环境](../1086-cold-2b7bcb1f/README.md)。补丁只改变测试夹具。audit.py 支持将分批结果目录逐一传入，逐图只接受一份成功回执。

```sh
cp -R ../1086-cold-2b7bcb1f/fixture ./fixture
patch -p0 <reference.patch
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT"
python audit.py "$ASSETS" "$OUT" > "$OUT/verified.json"
```
