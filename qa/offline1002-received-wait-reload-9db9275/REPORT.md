# #1002 首张成片等待指令已送达后刷新

使用 ComfyArt 主干 `9db927553255a86a232e4efd698da977db7cac9e`、已提交构建 `74d0b8fd4e5b19d719248280999ebab5097191b7` 和真实 Chromium。页面、WebSocket、项目自动保存、MCP、裁切及下载走本机环回。规划模型和供应商使用夹具，成片是模拟色块。真实供应商调用和费用均为零。 [回放脚本](test_main_headphones.py) · [测试日志](browser.log) · [JUnit](browser.xml)

用户在实际界面确认九格线稿和三个 1:1 成片。供应商夹具持有首张成片。真实 WebSocket 接收和旧页面 JavaScript 同时记录了针对首张持有卡的同一个 `wait_generation`。页面收到这条指令、持有卡已自动保存、指令仍未回执三项均满足后，才物理刷新。 [刷新前](before-reload.png) · [回执、原图指纹和提交记录](wire-manifest.json)

新页面与服务端重建连接，轮询并放置原任务 `ws:task2`，提交保持两次。旧等待未收到回复，后台报 `error:browser_tab` 并暂停。首张成片在画布上可见，台账仍是已提交，剩余两张未提交。测试期望一张预览加三张成片，实际只有预览加首张成片。该断言在 32.66 秒的回放中失败。 [刷新后画布和聊天错误](after-reload.png)

回放在原主干工作树启动，使用已有 Node 依赖、Python 测试环境、本机 Chromium、环回守卫和固定 SHA-256 的历史线稿原图。 [启动脚本](launch-browser.sh) · [环回守卫源码](loopback.c) · [历史线稿原图](https://github.com/ganjmeng/ComfyArt/blob/ffc403b0d47530f2d42f6bfd845c7e9890bca8ae/911/wavespeed/20261117-5cf1a349-preview-hold/preview-9x16.png)
