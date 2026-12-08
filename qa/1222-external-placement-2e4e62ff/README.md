# 外部 MCP 参考图与费用确认回放

候选 `2e4e62ff491c4424131b8c78f739f4f17ce10ca7` 直接基于 `6d54b8d99884a57de98dfa781fd8a09a0a2a944e`。Tree 为 `a2915ec3f8ede02310a665aa7124414118ef39a9`，Chromium 加载的 dist 为 `074810d8df6fdd7c71e2fa8a53056cb38482fa37`。[原版 Gate 48084779066](https://github.com/ganjmeng/ComfyArt/actions/runs/48084779066)

这条回放使用 Meta 广告终稿的 Feed 4:5 和两张合成参考图。它驱动真实的 MCP、问答、浏览器命令和 WaveSpeed 入口。浏览器保留原有运行确认及费用弹窗。服务器锁定同轮版位、模型、参考图字节及顺序、请求和报价上限，实发前再次按最终请求核价。全程使用回环模拟供应商，实际消费 US$0。

## 真实 Chromium 截图

原有运行确认与 75 积分费用确认。

![运行确认](screenshots/01-run-approval.png)

![75 积分确认](screenshots/02-price-modal.png)

| 原生操作 | 响应 | 供应商模拟上传 | 生成 POST |
| --- | ---: | ---: | ---: |
| 同价继续 | 200 | 2 | 1 |
| 点取消 | 未发出确认请求 | 0 | 0 |
| 从 US$0.75 涨至 US$1.20 | 400 | 2 | 0 |
| 两张参考中的第一张被替换 | 400 | 0 | 0 |
| 同轮改答 Story 9:16 后确认旧卡 | 400 | 0 | 0 |
| 模拟供应商 503 且无任务 ID | 502，结果待确认 | 2 | 1 |

涨价、替换素材、替换版位均显示「报价已更新，请确认当前费用。尚未提交。」素材或版位变化后需要重备请求。当前文案共用同一提示，尚未给出具体变化原因。503 未知状态另有「结果待确认。关闭不代表取消任务或未扣费，请先核对任务记录，不要重复提交。」继续生成按钮保持禁用，回放只记录一次提交。

<details>
<summary>展开操作结果截图</summary>

![同价单次模拟提交](screenshots/03-accepted.png)

![取消](screenshots/04-cancel.png)

![涨价](screenshots/05-price-rise.png)

![更换参考图](screenshots/06-reference-replaced.png)

![版位改答 Story](screenshots/07-placement-changed.png)

![503 结果待确认](screenshots/08-unconfirmed.png)

</details>

## 回测

旧版在同价稳定、价格升高、取消、旧风格参考四项通过。旧版六条红测显示跳过首张报价、伪造确认金额、重复确认、换图、倒序和旧版位仍可能触发一次或第二次生成。修复后全套 10/10，相邻共用流程 235/235，精确 Chromium 6/6。所有测试用量均为模拟值。[结构化回执](receipt.json) · [旧版 JUnit](junit/red.xml) · [修复版 JUnit](junit/green.xml) · [Chromium JUnit](junit/chromium.xml)

浏览器回放以真实 HTTP 发出外部 MCP 请求，宿主的助手会话由本地测试脚本保持活跃。附图是测试素材，未启动真实商业 CLI，未评审成品设计。老路径兼容性以风格引用对照验证。基础图、非会话交付引用和多图请求不进入本次保护范围。

使用同一个本地 Git 仓库读取两条提交。运行需要仓库现有 Python 测试环境、Chromium 和系统 C 编译器。脚本清空继承环境并限制到回环。旧版红测退出码 1。

```sh
bash fixture/backend.sh /path/to/ComfyArt 6d54b8d9 /tmp/external-old.xml
bash fixture/backend.sh /path/to/ComfyArt 2e4e62ff /tmp/external-fixed.xml
bash fixture/replay.sh /path/to/ComfyArt 2e4e62ff /tmp/external-chromium
```
