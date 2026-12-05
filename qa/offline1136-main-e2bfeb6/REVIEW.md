# #1136 CRT 接入主干的共享报价

候选 `e2bfeb6cca4a7ea6fe93e4038469bec97b49b38e` 的第一父为原 PR `67615da`，第二父为已合入共享审批的 main `9db9275`。CRT 的单张上限由 `images_max` 声明，报价、扣减、SQLite 恢复和回放沿用共享门禁。

固定混合报价含 CRT、PPT 和视频。Start 后只给两个图片额度，视频走其原有授权路径。重启恢复后，已提交的图片只回放，未获批准的图不提交，另一条已批准的图片仍可提交。CRT 的 Start/Cancel、代理计划比例、Multi-angle 和包装 pin 均包含在定向运行内。

前端构建通过，定向测试 1,026 项通过。单独 Chromium 广场入口回放通过。真实供应商调用与费用为零。沿用现有三方签署和同 brief 实图验收要求。

![CRT 广场入口加载后的输入区](crt-composer-fixture.png)

[1,026 项日志](validation.log) · [Chromium 截图复跑](crt-browser.log) · [GitHub Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47560154463/job/145799319737) · [此前同 brief Lovart 问询对照](https://github.com/ganjmeng/ComfyArt/pull/1136#issuecomment-7441526002)
