# #23 晨屿咖啡方向板 · 长等待候选报价回测

候选 `a2f90b669d8188898140be9bc0967149b469a2b2` 的整树为 `8615a5f6c064322088e3a022e6bcf7a49603890c`，打包树为 `beca1a027a80cf6b81d67917345eb996fc0692bc`。直接父提交是 #1096 `3a03eb76`。独立校验确认候选只带 #1207 的两文件续租修复；打包产物和冻结规划输入一致。

## 回测

```
./run.sh /path/to/heartbeat/ComfyArt pins-a2f90b66.json /path/to/new-dry-result dry
```

官方阶段校验同一候选的长等待原生证据，要求供应商替身结果在租约 TTL 之后释放、运行续租成功、一次 Start 后放置的画布图与原件哈希一致、方向卡仍待选择。官方报价只发送 `2k` 和 `2:3` 计价参数，媒体全部封锁，同一提交只能外发一笔报价。原生取消截图遮去余额组件，回执仅保留余额变化。旧候选的官方证据单独留存。

[候选校验器](verify_candidate.py) · [长等待证据校验器](verify_delay.py) · [本地原生取消回执](dry-a2f90b66/evidence.json) · [旧候选官方证据](../comfyart-1096-official-quote/README.md)

## 实测结果

原生报价回测通过 1 项。WaveSpeed 对 `openai/gpt-image-2.6-flare/text-to-image` 的一次报价返回 HTTP 200、US$0.09，应用显示 9 积分。首阶段提示 SHA-256 为 `cb983e22494d27c47600e673b217e3167fe92a9d0926c4fc34ca14080b7b0802`。同一张原生确认卡点击取消，HTTP 202，终态 `user_stop:quote_declined`。未上传参考图，生成提交、画布新增、第二阶段报价及余额变化均为零。

独立回环长等待证明中，替身供应商在 105.007 秒释放结果，租约 TTL 为 60 秒，记录到六次租约保持事件，最后一次为 100.150 秒。方向板落画布后，方向选择保持空白。发布的官方回执绑定延迟观察与落画布回执的哈希。原 `3a03eb76` 的独立回环证据也完成画布落图，但只记录了等待开始后 0.010 秒的一次保持事件。

[报价截图](official-a2f90b66/02-native-quote.png) · [取消截图](official-a2f90b66/03-native-cancelled.png) · [官方报价与取消](official-a2f90b66/evidence.json) · [供应商白名单记录](official-a2f90b66/supplier-ledger.jsonl) · [延迟观察](delayed-proof-a2f90b66/delayed-observation.json) · [落画布回执](delayed-proof-a2f90b66/one-image-receipt.json)
