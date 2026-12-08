# 野白原方向卡的项目重开复验

重开同一个项目时，三张已保存的画板先恢复；新页以空对话进入，能在「历史对话」看到原会话处于进行中。此前回放在这个页面直接查找待答卡，未打开原会话。

![已重开的画布和进行中的原历史对话](draft/01-reopened-project-with-history.jpg)

选择原会话后，应用读取其历史消息和服务器已保存的 pending ask。原 `ask_id` 重新显示，同一张卡有三项未预选方向，提交按钮仍禁用。A、B、C 缩略图均已解码，并逐一下载核对与三张实付 PNG 的 SHA-256 相同。恢复动作无新增报价、上传、供应商任务或扣费，测试止于选向前。

![从历史对话恢复的原方向卡，提交按钮禁用](draft/02-same-chat-protected-direction.png)

| 精确候选 | 回执 | Chromium |
| --- | --- | --- |
| 正式 Draft `331059cb` | [已恢复的三张原件和零新增操作](draft/reopen-receipt.json) | [1/1](draft/browser.xml) |
| 归档实付回放候选 `b0d10906` | [独立核对](paid-replay/reopen-receipt.json) | [1/1](paid-replay/browser.xml) |

两个候选使用同一前端产物 `6ff1e996`。当前共享启动路径加载项目的聊天列表，历史对话入口选择会话后才加载对话与待答卡。这次补齐原回放的会话入口，使用现有产品行为。预览是正式 Draft 的真实 Chromium 截图，第一张裁去右侧测试余额显示。此次验证覆盖浏览器新页，同一回环应用中的原会话仍在等待。Lovart 原图与正式阶段签收另沿原台账。 [前序色板与原件对照](../1100-yebai-editable-abc-b0d10906/README.md) · [三张实付原件](../1100-yebai-grounded-b0d10906/README.md) · [PR #1100](https://github.com/ganjmeng/ComfyArt/pull/1100)

## 重跑

提供精确候选工作树、可运行 Playwright 的测试 Python 和三张 `board-01.png` 至 `board-03.png` 实付归档。本脚本清空环境并限制回环，使用原生项目界面及真实 HTTP 入口。以下示例验正式 Draft，`pin-b0d10906.json` 可用于另一个冻结候选。

```bash
run_base=$(mktemp -d)
cp fixture/replay-base/* "$run_base/"
cp fixture/pin-331059cb.json "$run_base/pin.json"
bash fixture/run.sh "$run_base" /path/to/ComfyArt \
  /path/to/review-assets/qa/1100-yebai-grounded-b0d10906/live \
  fixture/quote /tmp/yebai-chat-reopen
```

`YEBAI_TEST_PYTHON` 和 `YEBAI_TEST_PYTHONPATH` 可指向已安装依赖。
