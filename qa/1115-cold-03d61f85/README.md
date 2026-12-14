# #1115 换装原件复验 · #1392 仍为草稿

两张图冷开导出无损。两位 6.3 Astra 在两个尺寸都更喜欢 Lovart。ComfyArt 原件未通过「其他不变」。本轮没有付费生成，也没有验证 #1392 新版的生成质量。

[历史回执](../1119-clothing-real-ordered-d3400216/receipt.json) · [来源](sources.json) · [选票](votes.json) · [导出校验](receipt.json)

![两输入及历史双侧成品](../1119-clothing-real-ordered-d3400216/paired-comparison.jpg)

## 同一份简报与选择

把第二张图里的这件T恤换到第一张图这个人身上，其他不变，3:4竖版。不要加任何文字。

沿用历史答案 A，整套上装替换。取 review-assets 139fd910 下人物、服装和两侧实付原件。按回执匹配四份 SHA-256。ComfyArt 来自 d3400216。排除后续排版和 3:4 适配稿。

两名独立评审只看匿名图，候选顺序相反，先锁定 320 宽，再看 1000 宽。两档各 2 票给 Lovart。严格达标票为 Lovart 1/2、ComfyArt 0/2。对 Lovart 的保留意见涉及脸部、腰带和地面变化。两人都指出 ComfyArt 的前臂变直、胸印偏小和腰带上方白边。白边成因未证实。

## 在 320 像素宽的图上复核

画面左侧前臂的外缘向内偏移，削弱了弯肘插兜的姿势。胸前印花的亮部跨度也偏小。

图 | 前臂外缘横坐标 | 胸印亮部跨度
---|---|---
人物参考 | 109、110、111、113、115 | 无
Lovart | 109、110、111、112、114 | 49、47、46
ComfyArt | 117、117、117、118、119 | 43、40、40

[测量脚本](measure.py) 在 y 为 160 至 176 每隔 4 行，从墙向手臂寻找红通道低于 186 的首列。胸前局部以绿通道 120、145、160 三档统计至少 5 像素超阈值的列跨度。只描述这组固定构图，不能推断人体骨点或衣物实际尺寸。下轮核对肘部到手位的弧度、印花相对衣宽和腰带上沿，同时检查脸、裤装与场景。

## 回放

[主干版本](pin.json) 03d61f85。两次独立导入，分别保存并重启 Chromium，服务保持运行，ComfyUI 宿主用替身。2 例通过，6.2 Sol 复算通过。Lovart 1536×2048，ComfyArt 1664×2224，后者相对 3:4 偏差约 0.24%。重开后灯箱下载与源逐字节一致。各侧 1× 导出重开前后字节相同，相对原件 PNG 编码不同，尺寸与 RGBA 一致。未恢复历史生成会话。

从本目录按[环境说明](../1086-cold-2b7bcb1f/README.md) 复跑。另需 ImageMagick convert。REPO 和 ASSETS 分别为干净应用检出与 review-assets 根目录，OUT 和 VIEWS 为两个尚不存在的目录，均使用绝对路径。

```sh
cp -R ../1086-cold-2b7bcb1f/fixture ./fixture
python measure.py "$ASSETS" "$VIEWS"
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT"
python fixture/check.py "$ASSETS" "$OUT" > "$OUT/verified.json"
diff receipt.json "$OUT/verified.json"
```
