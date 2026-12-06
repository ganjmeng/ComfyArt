# #1108 人像棚拍原生 Chromium 回放

验证本地同步候选 `e469dd63d826d86c780f192f4fca0a41c4071f64`、源码树 `cc33f3b2f86b06115488442f230905e0c0e57777` 及前端树 `11af3f3bfa27b4457f790846a0789f288211695f`。已核对 148 个受 Git 跟踪的前端文件；记录对应该精确候选。 [提交与前端树](pins.json) · [前端文件 SHA-256](tracked-dist-sha256.txt)

用 Lovart 存档原 PNG（1776×2368，SHA-256 `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4`）和「帮我用这张照片做一组专业形象照。」从技能广场直进 composer。上传后从画布下载的字节与原 PNG 相同。三题在同一问询卡内，选项无预选，均有自由输入。A/A/A 依次选三个景别、原有休闲造型、纯色棚拍背景。问询显示时，上游替身报价、上传和生成均为零。Lovart 历史运行三张 1536×2048，界面共享余额变动 51 积分。 [Lovart 原图与问询](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio) · [冻结用例](fixture/CASE.json)

![ComfyArt 三题零预选问询](chromium/01-question.png)

原生 Chromium 收到一张三行报价，经一次确认返回 HTTP 202。三条报价与实际 MCP 转发均为 3:4、2K、Sunburst Edit，每条仅携带本次真实上传原 PNG。上游实际收到的裁切分别为头肩特写、大腿上缘以上的半身及小腿中部以上的七分身。各生成任务为独立 holder，三张模拟输出逐字节从画布下载并匹配各自景别。终局自检显示预期 3、生成 3、落图 3，纯文收口且无额外提问。 [报价、确认、真实转发和落图回执](chromium/evidence.json)

![ComfyArt 三景别报价](chromium/02-three-shot-quote.png)

![ComfyArt 画布中的独立三景别回放输出](chromium/03-canvas.png)

测试通过，用时 8.00 秒。LLM 和供应商均为本机替身，真实供应商调用及支出为零。三张几何测试图用于验证景别、比例、来源与落图传输。Lovart 真实视觉质量及历史费用单独见归档。 [pytest](chromium/browser.log) · [JUnit](chromium/browser.xml)

## 复跑

在 Unix 工作区检出固定 SHA，安装项目测试依赖和 Playwright Python，且 `/usr/bin/chromium` 可执行。脚本使用独立 HOME、实际 HTTP MCP 路由和本机 LLM、供应商。每次使用干净的输出目录。

```bash
export STUDIO_CASE_DIR=/absolute/path/to/portrait-studio-native-e469dd6
cc -shared -fPIC -o /tmp/studio-replay-loopback.so "$STUDIO_CASE_DIR/fixture/loopback.c" -ldl
export STUDIO_QA_LOOPBACK_PRELOAD=/tmp/studio-replay-loopback.so
export STUDIO_QA_ARCHIVE_DIR="$STUDIO_CASE_DIR/inputs"
export STUDIO_QA_PINS="$STUDIO_CASE_DIR/pins.json"
export STUDIO_QA_OUT="$(mktemp -d /tmp/studio-replay.XXXXXX)"
bash "$STUDIO_CASE_DIR/fixture/run.sh" native-same-input
```
