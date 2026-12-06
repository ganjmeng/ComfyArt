# #1108 只询问缺失背景的原生回放

两次以同一真实 composer 上传 Lovart 冻结 PNG（1776×2368，SHA-256 `008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4`），从画布下载逐字节核对。两次 Send 均保留同一真实来源，输入为「用这张照片做三张专业形象照：头肩特写、半身、七分身。保留原有休闲造型，棚拍背景颜色还没决定。」模型替身均发一次 `page_count=1` 的 `ps_scene` 原生 Ask，只提出尚缺背景问题。

| 提交 | Chromium 实际问询 | 零预选 | 浏览器提交后返回的问询角色 | 复跑 |
| --- | --- | --- | --- | --- |
| `e469dd63` | 三题，固定景别、服装、背景措辞 | 3/3 | `ps_shots`、`ps_outfit`、`ps_scene` | 7.93 秒通过 |
| `4e6c3b44` | 一题，原样显示「三张照片统一用哪种棚拍背景颜色？」及本轮浅灰蓝、暖米色选项 | 1/1 | `ps_scene` | 7.73 秒通过 |

![改动前，重复询问已经确定的景别和服装](legacy/01-question.png)

![改动后，仅显示未确定的背景问题](partial/01-question.png)

两个候选分别核对 148 个受 Git 跟踪的前端产物。浏览器点击选项后按原生提交，真实 HTTP 回执为 202。模型收到实际已答字段并纯文收口。每轮供应商报价、上传、生成及外网请求均为零。 [旧版提交与结果](legacy/pins.json) · [旧版完整回执](legacy/evidence.json) · [候选提交与结果](partial/pins.json) · [候选完整回执](partial/evidence.json)

## 复跑

检出欲比较的精确提交，在安装项目测试依赖、Playwright Python 和 Chromium 的 Unix 工作区运行。将 `STUDIO_QA_ARCHIVE_DIR` 指向同次正向回放归档的 `inputs/`。按选择的版本指定 `STUDIO_QA_PINS` 指向本目录的 `legacy/pins.json` 或 `partial/pins.json`。每次使用干净的输出目录。 [正向资料与冻结输入](../portrait-studio-native-e469dd6/REPORT.md)

```bash
export PARTIAL_CASE_DIR=/absolute/path/to/portrait-studio-partial-intake-4e6c3b4
cc -shared -fPIC -o /tmp/studio-partial-loopback.so "$PARTIAL_CASE_DIR/fixture/loopback.c" -ldl
export STUDIO_QA_LOOPBACK_PRELOAD=/tmp/studio-partial-loopback.so
export STUDIO_QA_OUT="$(mktemp -d /tmp/studio-partial.XXXXXX)"
bash "$PARTIAL_CASE_DIR/fixture/run.sh" native-partial-intake
```
