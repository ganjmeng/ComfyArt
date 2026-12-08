# #1216 备用局部重绘丢失供应商回执

Chromium 回放使用 `25c23987d68ad05931db4abc69839de7faf452e0` 的生产浏览器包，树 `d027cd4cd5600db9660d12a72270e5af93f0b574`，dist `59c838c41caff245fa4fcaefdf75d43fe53c0c92`。原生工具栏上传带标记的本机合成棋盘 PNG，聊天按已选画布图片运行矩形重绘。Sunburst 首单在本机替身报告故障，经两次独立报价确认后改用 Flare edit。两个测试各接收一个 Flare POST，分别返回缺少任务 ID 的 HTTP 200 或在返回收据前断开连接。没有真实供应商请求，实际费用为 US$0。

![供应商响应缺任务号后，画布仍有结果待确认占位](missing-task-id.jpg)

![供应商在回执前断开后，画布仍有结果待确认占位](drop-connection.jpg)

两条分支在生产浏览器各保留一个「结果待确认」占位，任务 ID 留空，提示「暂时无法确认处理结果，请勿重复提交」。原图保留为画布唯一图像，交付缩略图计数为 0。每条分支只向已经取得 ID 的初始 Sunburst 任务轮询。备用额外 POST 和重新切换卡均为 0。

`edit_region` 结构回执为 `status: unknown`、`possibly_billed: true`、`fallback_blocked: true`，媒体交付为空。生成账本在每条分支仅保存一笔 Flare `noTaskId`，`task_id: null`。其中 US$0.17 是事前报价参考。用量账本中此备用步骤为 `unknown`，金额 `null`，没有把报价记成实际扣费。

聊天同屏还显示自检未过、「继续」和「请稍后再试」。这与画布占位的「请勿重复提交」给出不同指引。回放覆盖自动收尾，用户主动点击「继续」后的行为待验。

## 回放

在 Linux 准备精确 ComfyArt Git 检出、仓库测试依赖、Chromium 和 C 编译器。脚本使用 `/dev/shm` 作为隔离测试项目目录，仅连接 loopback。可以用 `MASK_QA_PYTHON`、`MASK_QA_PYTHONPATH` 和 `MASK_QA_CHROMIUM` 指定本地安装位置。

```bash
MASK_QA_PYTHON=/path/to/test-venv/bin/python \
MASK_QA_PYTHONPATH=/path/to/test-dependencies \
bash run-proof.sh /path/to/ComfyArt 25c23987d68ad05931db4abc69839de7faf452e0 /path/to/new-review-output
```

`browser.xml` 是测试结果，两份 JSON 是脱敏链路回执，`sha256sum -c SHA256SUMS` 校验这些证据及回放文件。
