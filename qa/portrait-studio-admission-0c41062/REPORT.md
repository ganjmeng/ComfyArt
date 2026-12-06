# #1108 人像棚拍来源与景别准入的原生验收

验证精确联合候选 `0c41062be1f411b066632575b993ed2845b7b2ab`，源码树 `c5fd95f4f438b6b732f83e10928a64dc184b01d6`，前端树 `6ff5491100ebee1933d6bbfb0c8939486af4497c`。五条原生 Chromium 回放复用真实技能广场、composer、Local Agent 与 HTTP MCP。各自校验全部 148 个受 Git 跟踪的前端产物。 [提交和树](pins.json) · [前端 SHA-256](tracked-dist-sha256.txt)

| 回放 | 浏览器与供应商替身观察 | 耗时 |
| --- | --- | ---: |
| 完整 A/A/A | 一张零预选问询、一次三行确认；头肩特写、半身、七分身三张全部落图 | 9.48 秒 |
| 只缺背景 | 仅显示一条自定义、零预选的背景问题，收到实际 `ps_scene=A`，纯文收口 | 5.60 秒 |
| 错用已有画布图 | 原人像为 Send 唯一附件，错误图由真实 `get_canvas` 选出；明确拒绝且未打开报价 | 8.21 秒 |
| 只允许半身却请求特写 | 实际回答范围 C 半身、其余 A；特写在报价前被拒绝 | 7.69 秒 |
| 无附图 | 真实 Send 零引用，复跑刻意请求报价；返回需附主参考图 | 4.65 秒 |

![已有信息保持，原生问询只补背景](background/01-question.png)

![同一张原人像支持三种实际景别的确认](full/02-three-shot-quote.png)

![三个可区分的模拟输出实际落在画布](full/03-canvas.png)

完整行使用 Lovart 同一张原 PNG、同一 brief、同一 A/A/A。实际 upload SHA-256 `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4`，与浏览器原图下载等字节。唯一报价确认 HTTP 202，之后三条 3:4／2K Sunburst Edit POST 分别包含**一个**引用，各 POST 中引用文件均为该原图。传输中记录三次本机上传，三次散列完全相同。每个已落图 holder 的三种裁切提示和 PNG 字节分开匹配。终局自检 3/3/3，且无额外问询。真实供应商调用和费用均为零。 [完整回放请求与落图回执](full/evidence.json) · [Lovart 冻结原图与三张历史作品](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/portrait-studio)

三条反例均通过真实 Local 的报价前检查，被模型收到各自拒绝原因。每条记录 **0** 次 Local 定价函数调用、**0** 张报价或 Start 卡，以及 **0** 次本地供应商替身的报价、上传和生成。共享自检对这些故意阻断生成的尝试记录未交付并暂停，原始终态收在证据中。此前相同错源情形在 `e469dd63` 反例获得报价并送出三条错源请求。 [错误来源回执](wrong-existing/evidence.json) · [超出已确认景别的回执](half-only/evidence.json) · [缺图回执](missing-ref/evidence.json) · [修复前错源运行](../portrait-studio-origin-red-e469dd6/REPORT.md)

## 复跑

在 Unix 工作区检出固定 SHA，安装项目测试依赖和 Playwright Python，且 `/usr/bin/chromium` 可执行。五条回放都使用隔离缓存、本机 LLM 与本机供应商。将 `STUDIO_QA_ARCHIVE_DIR` 指向已封存正向归档里的 `inputs/`，按需将 `STUDIO_GATE_PYTEST` 指向测试环境的绝对 pytest 路径。 [原图与合成测试图](../portrait-studio-native-e469dd6/REPORT.md)

```bash
export GATE_CASE_DIR=/absolute/path/to/portrait-studio-admission-0c41062
export STUDIO_EXACT_HEAD=0c41062be1f411b066632575b993ed2845b7b2ab
export STUDIO_EXACT_TREE=c5fd95f4f438b6b732f83e10928a64dc184b01d6
export STUDIO_EXACT_DIST=6ff5491100ebee1933d6bbfb0c8939486af4497c
export STUDIO_GATE_RUN_DIR="$(mktemp -d /tmp/studio-admission.XXXXXX)"
export STUDIO_GATE_PYTEST="$(command -v pytest)"
cc -shared -fPIC -o /tmp/studio-admission-loopback.so "$GATE_CASE_DIR/fixture/loopback.c" -ldl
export STUDIO_QA_LOOPBACK_PRELOAD=/tmp/studio-admission-loopback.so
bash "$GATE_CASE_DIR/fixture/run-suite.sh"
```
