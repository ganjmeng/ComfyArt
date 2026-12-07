# #46 北岸一号照片对半海报回归

候选 `c7c115b3e6179a02b1cab107f70d185669aa28b5`，前端 `3ddb97c32b04f934c0fa52418e71fc94aa003aad`。真实 Chromium 经技能广场、Composer、MCP 与本机供应商完成四条回放。问卡初始零预选，三个自填框可编辑。用户实际提交 A／原句自填／B。新增外部请求与费用均为零。

![9:16 源图与 3:4 海报在当前 ComfyArt 画布落位](04-start-canvas.png)

确认分支先原生确认一条 9:16／2K 源图，再经 `wait_generation` 得到真实落位 shape。海报报价与 3:4／2K 提交沿用同一 shape 的 `content` 引用。两次 Start 均返回 HTTP 202，分别触发一次本地提交。唯一的源图上传与历史源图 SHA-256 一致；两张落位资产均保持档案原字节，分辨率为 1152×2048 和 1200×1600。 [零预选问卡](01-question-pending.png) · [原样自填与选择](02-answers-filled.png) · [源图与待确认的海报报价](03-anchor-and-poster-quote.png)

取消分支在第二报价点停止，只有一张源图。第二阶段新增上传和生成均为零。 [取消后画布](04-cancel-canvas.png)

恢复分支在第二笔本地任务历史查询模拟一次 HTTP 400。画布保留待确认的任务并自动保存；重载后同一任务查询返回 200，成品原件落板。截图确认启动遮罩已移除、两张图均已解码并可见。全程共两次本地提交，恢复阶段新增提交为零。从历史对话打开原回合后，聊天仍显示此前的未落板说明，画布已恢复成品。 [保存未决任务](05-history-pending.png) · [重载后同一成品](06-history-recovered.png)

独立比例分支在相同简报和选择上补充了可能的 7:5 分割比例、确定的 3:4 海报和 9:16 江岸源图。两次报价与提交分别采用各自的成品画幅，7:5 只在分割讨论中出现。此前 `794b7ec4` 误把 7:5 当成海报画幅，完成源图后未出现海报报价。 [独立比例回放](07-independent-ratios.png) · [比例红基线回执](receipt.json)

两张可见图片来自 Lovart 已付费档案，本次作为本地供应商固定响应，用于验证流程、来源、字节和落位。Lovart 历史两次自动提交共扣 32 积分，当前记录的积分来自模拟报价。存档海报带额外文字，归档只作为历史视觉证据。 [原始 Lovart 档案](https://github.com/ganjmeng/ComfyArt/tree/898ed4556a8e42519add0bbcc9f147b41de8dcb4/911/lovart-ai/photo-split-poster)

旧版本误将有效 PNG 来源凭证中的 SVG 片段归为 SVG。已支付流程对应的未决状态还写入了不合法的画布元数据。本回放在旧版本记录两次提交后仍只有源图，并保存失败画面。同一份 1200×1600 原件在候选中可正常落位。 [旧版场景](before-fix-canvas.png) · [机器回执](receipt.json) · [JUnit](browser.xml)

在 `review-assets` 工作树根目录执行。准备固定候选提交的工作树，安装仓库测试依赖、Chromium 和 C 编译器。设置 `REPLAY_PYTHON` 与 `REPLAY_CHROMIUM` 可指定环境路径，`REPLAY_PYTHONPATH` 可指向环境额外依赖。

```sh
bash qa/1192-photo-split-native-c7c115b3/run.sh \
  /path/to/ComfyArt \
  qa/1192-photo-split-native-c7c115b3/PIN.json \
  911/lovart-ai/photo-split-poster \
  qa/product-packaging-native-befc01b/fixture \
  /tmp/comfyart-photo-split-c7c115b3-replay \
  photo_split_replay
```

共享 `loopback_fixture.py` 和 `loopback.c` 沿用公开归档的原件，SHA-256 分别为 `8bfb0baf34cbdf07e0bea9fe34025be978af789aedc2022497d69129b6db44a1` 和 `0ba8969e984a42629e0b0d2a0122a566946554aa9df3ec5ebe1a4ee05a039ef0`。 [固定共享夹具](https://github.com/ganjmeng/ComfyArt/tree/898ed4556a8e42519add0bbcc9f147b41de8dcb4/qa/product-packaging-native-befc01b/fixture)
