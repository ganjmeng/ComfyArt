# #1002 多角度任务刷新回放

主干 `9db927553255a86a232e4efd698da977db7cac9e`，已提交构建目录 `74d0b8fd4e5b19d719248280999ebab5097191b7`。真实 Chromium 通过本机 aiohttp WebSocket 连接并执行页面的实际重载，旧连接关闭后新连接向后端注册。项目、自动保存、MCP 和裁切走应用路由。规划与供应商是本机夹具，执行器使用本机网络限制与无密钥环境。过程中未使用 SSH，真实供应商调用和费用均为零。 [脚本](test_main_headphones.py) · [浏览器日志](browser.log) · [JUnit](browser.xml)

两次都通过技能入口上传同一份 700×700 正面图，输入「商品详情页，纯白无缝背景」，选择 1:1 和构图 1、2、3。线稿报价模拟 9 积分，三项成片报价模拟 27 积分。首张成片已经提交并由本机供应商保持处理中。重载前项目实际自动保存了持有卡。重载后画布恢复同一张持有卡及同一个 `ws:task2`，新连接轮询后落图，期间提交数保持预览加首张成片两次。 [对照请求和内容指纹](flat-reload-wire.json)

| 重载时机 | 可见结果 | 提交和台账 |
| --- | --- | --- |
| 首张成片已提交，等待指令尚未发送 | 恢复首张并完成三张 2048×2048 成片。 [刷新前](before-wait--06-before-physical-reload.png) · [重开会话](before-wait--07-after-physical-reload.png) · [完成画布](before-wait--09-preview-and-three-mock-finals.png) | 四次提交和四项落图回执。预览带原图。三张成片各自带同一未改动原图和不同裁格，分别为 469×822、440×822、457×822。 [完整请求](before-wait--full-wire.json) |
| 首张成片已提交，旧连接已收到等待指令 | 新页面放置了首张成片，聊天报旧标签页在等待结束前关闭。 [刷新前](in-flight--06-before-physical-reload.png) · [重开会话](in-flight--07-after-physical-reload.png) · [暂停画布](in-flight--09-settled-canvas.png) | 旧等待指令没有回复或重发。测试将工具等待设为 7 秒，后端加 15 秒后报 `BrowserReplyUncertain`，以 `error:browser_tab` 暂停。首张已落图但台账仍为 submitted，后两张未发送，共两次提交。 [重载请求](in-flight--held-reload-wire.json) · [暂停后请求和台账](in-flight--settled-wire.json) |

控制回放通过，进行中回放只交付两项，未通过四项交付断言。两个用例总耗时 47.89 秒，发生中断的 Agent 回合用时 25.73 秒。裁切来自历史 WaveSpeed 线稿原图，成片是模拟彩块。 [历史原始线稿](https://github.com/ganjmeng/ComfyArt/blob/ffc403b0d47530f2d42f6bfd845c7e9890bca8ae/911/wavespeed/20261117-5cf1a349-preview-hold/preview-9x16.png)

[使用实际 SQLite 检查手动 Retry](MANUAL-RETRY.md)
