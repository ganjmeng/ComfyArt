# #1108 人像三联照冷开与双档复核

两名 6.3 Astra 在两个尺寸均优选 Lovart 原始整套。两人都认为单张候选里全身裁片最适合换掉我方第三张，替换后整套仍选 Lovart。#1399 保留 Draft。

**时间范围**　这是可从 review-assets 44e3c635 取回的历史样本。另有 [12 月 14 日实付记录](https://github.com/ganjmeng/ComfyArt/issues/1108#issuecomment-7686811523)，只留在旧工作区的 e4047978 组及其 MD、ZIP 取景原件本次未找到，未复算。下文不覆盖该组或 #1399 当前版本。

## 原始组配对

[原照](../../911/lovart-ai/portrait-studio/person-input.png) SHA-256 以 008150f5 开头。两边均为「帮我用这张照片做一组专业形象照。」及 A/A/A，要求三景别、原休闲造型和纯色棚拍。[Lovart 记录](../../911/lovart-ai/portrait-studio/notes.txt) 中的界面顺序与文件编号不同，按成品内容配对。[我方实付回执](../1108-real-portraits-3cecf086/receipt.json) 含三次上传哈希和落板指纹。

景别 | Lovart | ComfyArt 3cecf086
---|---|---
特写 | ![03](../../911/lovart-ai/portrait-studio/result-03.png) | ![特写](../1108-real-portraits-3cecf086/closeup-original.png)
半身 | ![01](../../911/lovart-ai/portrait-studio/result-01.png) | ![半身](../1108-real-portraits-3cecf086/half-original.png)
七分身 | ![02](../../911/lovart-ai/portrait-studio/result-02.png) | ![七分身](../1108-real-portraits-3cecf086/three_quarter-original.png)

## [盲评选票](votes.json)

两名独立评审以相反顺序看等宽匿名图，先锁 320 宽，再看 1000 宽。整套单独投票。

宽度 | 特写 | 半身 | 七分身 | 整套
---|---|---|---|---
320 | Lovart 2 | 各 1 | 各 1 | Lovart 2
1000 | Lovart 2 | Lovart 2 | Lovart 2 | Lovart 2

我方灰底和柔光稳定，但三张侧望相似，前两张缺项链，整组缺包。半身图手指压边。Lovart 的直视、轮廓光和肩胯变化更好，半身也偏长。优选不代表严格达标。

锁票后两人另看 1000 宽候选。[两次独立补拍](../1108-paid-single-three-quarter/REPORT.md) 分别是 redo1 和 redo2，均在膝附近收边，延续侧望。redo3 来自[普通 Agent 全身照本地裁片](../1108-paid-full-capture-5eb2cd61/REPORT.md)，直视、双手完整，景别区分更好，手臂和站姿仍僵。2480×3312 原件裁至 2028×2704，逐像素核对一致，不能据此算作技能自主完成或第三次单张七分身直出。

## 整组冷开

同一 dist，基线 03d61f85。每组在一个新项目里经 Dock 同批导入三张，保存后重启 Chromium，宿主仍运行。按 SHA-256 逐张对应，检查画布记录、灯箱原件、前后 1× 导出。无生成、无报价。三个项目分别为两组原作和一个修订对照组。未恢复历史生成会话。

基线前两组通过，修订组首次失败。两张不同图片都名为 three-quarter-original.png，测试宿主将 5b1332b3 覆写成 47793286。仅在测试宿主观察到。使用 [#1445](https://github.com/ganjmeng/ComfyArt/pull/1445) 修复后保持原名复跑，三组全过。九张灯箱下载各自与源字节相同，1× 导出重开前后字节相同，尺寸及 RGBA 与原件一致。详见[九份回执](receipt.json)及[测试版本](pin.json)。

## 复跑

按[共享环境说明](../1086-cold-2b7bcb1f/README.md) 准备，另需 ImageMagick convert。使用 pin.json 的干净应用检出 REPO、review-assets 根目录 ASSETS 及不存在的 OUT、VIEWS，均为绝对路径。在此目录执行以下命令。请保留 Python 断言。

```sh
mkdir fixture
cp ../1086-cold-2b7bcb1f/fixture/{run.sh,loopback.c,check.py} fixture/
cp reopen.py fixture/
python prepare.py "$ASSETS" "$VIEWS"
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT"
python verify.py "$ASSETS" "$OUT" > "$OUT/verified.json"
diff receipt.json "$OUT/verified.json"
```
