# 三次独立 Astra 实时工具交付 · #911 / #1226

应用 7eecf28d。[上轮固定操作基线](../native-reference-7eecf28d/README.md) 由测试程序决定步骤。本轮三个独立 6.3 Astra 会话只收到任务和本地客户端用法，未给尺寸、模型答案或命令序列。工具说明来自当前工作台的 tools/list。测试程序在操作者结束后才接管冷开复导。

| 任务 | 输入与目标 | 回执 |
|---|---|---|
| #1113 白墙 02 | 保留 400 宽现场图层，原样复用为独立可编辑画板，按原图像素导出并核对 | [trial.json](trial.json) |
| #1080 三参考 | 检查姿态、构图、墙与斜影、面貌发型和穿搭，提出一条修改建议。保留三张参考及成品，无论是否达标都按现状交付成品画板 | [review.json](review.json) |
| #1080 原文 | 相同成品和三张参考，使用完整原简报逐项审图 | [strict.json](strict.json) |

## 能力边界

操作者通过本地文件队列逐次调用浏览器工作台的真实 MCP。使用测试宿主、隔离项目和已归档原件，工具限本地读取、画布编辑和导出，未开放生成或计费。这里只测试外接 Astra 的工具选择和交付。没有运行默认线上模型、重新生成或签收。预览记录能证明工具返回图片，审图结论依据操作者报告。

冷开只重启 Chromium，服务端保持运行。每次检查原有图层、同源图像资产和新副本的父画板，核对 PNG 尺寸和回执 SHA-256。各案冷开前后的导出字节相同，解码 RGBA 与各自源图相同。未要求源 PNG 和导出 PNG 的编码一致。

## 现场观察

- #1113 单图。Astra 用 get_canvas 读取源像素，创建 3584×4800 画板，以 1∶1 复用完整素材，索取原图层和画板的并排预览。6 次工具操作，导出后又检查了画布。PNG 摘要与固定流程相同。
- #1080 简述任务。操作者从四张图中选对了 1792×2400 成品。先请求四图预览，再看新画板，主动裁取参考二和成品对照，成品局部占全图约 3.52%。Sol 复核了返回区域和两轮交付像素。操作者认为站姿基本一致，建议放宽裤脚，遗漏了[历史换序盲评](../1080-cold-7e1b98de/README.md)指出的头颈回正。简述任务保留了检查站姿的要求，但省略了原简报的「完全不变」。
- #1080 完整原简报。[严格复核回执](strict.json) 记录 10 次操作。操作者查看四图，逐一对照面貌、衣着、姿态场景的局部，再看成品与新画板。指出成品头部回正、肩线变平、墙面孔洞及头影有变化，判定未达标。建议保留参考一的原墙和投影，限制人物编辑范围并对齐头肩。未实施修改。三轮交付共 6 份 PNG，两个 #1080 会话的成品文件也逐字节相同。

两次 #1080 会话独立运行，措辞与操作均有差异。只有完整原简报这一轮识别出此前记录的头肩偏差。不能凭一次对照断定措辞影响大小。后续应保留用户对每张参考的原始约束，并对照对应部位的实际图像。

[同源输入与历史成品](../1080-cold-7e1b98de/README.md)

姿态参考 | ComfyArt 待审成品
---|---
![图一](../../911/person-swap/ref1-pose-scene.png) | ![成品](../pr1082-d52cf104/originals/ws_21ab8ba8e81c_0.png)

## 复跑与复核

使用 Python 3.11+ 和[已有浏览器环境](../1086-cold-2b7bcb1f/README.md)。从本目录执行，REPO 是干净的 7eecf28d 应用检出，ASSETS 为 review-assets 根目录，OUT 是全新输出目录。均用绝对路径。不同任务串行运行，每次换 OUT 并单独创建 CASE。fixture 沿用同一份回环限制器。单图首轮在加入可选参考列表前运行，发布版兼容两种清单。

```bash
TASK=trial   # trial、review 或 strict
CASE=$(mktemp -d)
LABEL=review
MANIFEST=review-sources.json
if [[ "$TASK" == trial ]]; then LABEL=trial; MANIFEST=sources.json; fi
mkdir "$CASE/fixture"
cp pin.json "$CASE/"
cp "$MANIFEST" "$CASE/sources.json"
cp ../1086-cold-2b7bcb1f/fixture/{run.sh,loopback.c} "$CASE/fixture/"
cp reopen.py "$CASE/fixture/"
echo "$OUT/$LABEL"
bash "$CASE/fixture/run.sh" "$REPO" "$ASSETS" "$OUT"
python verify.py "$ASSETS" "$MANIFEST" "$OUT" > "$OUT/verified.json"
```

向新的独立操作者只提供 tasks.json 对应任务、客户端和上方输出的会话路径 SESSION。另开终端，使用以下方式逐次调用。工具无预选。操作者自行看会话内返回的图片，完成后发 finish。最多 23 次实际调用，单次空闲超时 360 秒。结果可能随决策变化。

```bash
python client.py "$SESSION" list
python client.py "$SESSION" describe "$TOOL"
python client.py "$SESSION" "$TOOL" "$JSON_ARGUMENTS"
python client.py "$SESSION" finish
```

原始请求、预览与生成的 PNG 仅保存在本次测试工作区。公开回执由 verify.py 从本地记录提取尺寸、工具顺序、预览范围和摘要；不包含工作区网址或原始会话。校验使用普通 Python 断言，请勿使用优化模式。
