# #395 共用运行租约心跳

#27 真实棚拍由同一件原衣生成一张供应商 PNG，浏览器放置成功后聊天状态仍报 `lease_lost`。原生回环重用该原件，延迟 100 秒能重现。同一候选即时返回时可正常 Done。 [真实原件和原版复现](../1107-studio-default-real-dac5b42e/README.md)

Agent 循环使用的 `RunPolicy` 提供下标访问，心跳间隔却调用了未实现的 `.get()`。续租任务异常退出，收尾检查点仍尝试写原租约。9 秒租约配 18 秒回环时，原所有者未变，工具返回时检查点已过期。修复统一使用策略对象公开的下标访问，保留现有间隔和租约所有权检查。 [短窗口追踪](baseline/lease-trace.jsonl)

更新现有长调用回归，使它运行真实间隔读取逻辑后再压缩时间。主干旧代码对照失败，补丁版 Agent 预算、续租和等待时间 103 项通过。 [失败基线](baseline/old-heartbeat.xml) · [修复后 103 项](fixed/fixed-heartbeat.xml)

将同一个共享改动叠到 #27 来源校验候选 `09d28317` 后，真实原件延迟 100 秒回放 1/1。一次 Start、两次同参数报价、一次本机原衣上传和一次本机编辑。新图只落一张，终态 Done，下载 1664×2224 PNG 与原件 SHA-256 `ee95de95e4853082cb7054d27e2ed6dc7669054af9dc58af9ae1555658097c93` 相同。无外部供应商请求、无新增费用。 [原生回执](native/evidence.json) · [100 秒 JUnit](native/browser.xml) · [托管原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47823543085)

![修复后保留同一张已购原件并正常结束的原生画布](native/04-canvas.png)

## 复跑

按 [候选固定值](fixed/studio-fixed-pins.json) 使用 `09d28317`，或将 [共用修复补丁](fixed/heartbeat.patch) 应用到冻结的 `dac5b42e`。沿用 [原件回放夹具](../1107-studio-default-real-dac5b42e/fixture/run-replay.sh)，传入冻结原衣和新输出目录。设置 `STUDIO_LOOPBACK_RESULT_DELAY=100`，用 `STUDIO_CANDIDATE_PINS` 固定源码和产物树。夹具限制网络为本机回环。
