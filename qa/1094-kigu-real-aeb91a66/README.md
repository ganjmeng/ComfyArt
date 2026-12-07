# #22 KIGU 默认路径的首次同源实付

固定 Draft #1094 `aeb91a6678623fcecfd8976daae32b6205482a8b`。左 Lovart 与右 ComfyArt 使用同一张窗边桌面原照，SHA-256 `8fbf521622f6e3fb8aca6bfaf406e5db555d99a87ae2c7583457cfa62a7319b1`。左侧按原简报生成一张 2048×2048 PNG，17 积分。

右侧原生进入技能，无额外问询。正式询价按一次原生 Cancel，零上传和生成。正式出图时一次 Start，原照上传一次并只提交一个 GPT Image 2.6 Flare Edit 任务。模型由产品 Auto 路由选择，冻结规划回答在本机。报价 1:1、2K，画布请求 2048×2048。原件实际 **1920×1920**，生产交付保留原字节，供应商原件和画布下载同 SHA-256 `db4509357eecb1c98316ed56d099bb801f4eef5adade056c9be50517b1c93177`。生成任务、原生报价与余额差 **US$0.1035** 核对一致。首次运行在放行前因测试夹具缺少辅助模块而退出，供应商账务仅有价格查询。

![同一原照、Lovart 与 ComfyArt 真实原件，含缩小对照](review/real-logo-comparison.jpg)

两位独立审阅者认可窗框、桌角斜线、圆柱笔筒、近白单色背景和无文字。右图将窗框、桌面与腿裁满画布，并保留笔杆、额外装饰线和很薄的间距。全幅比较中深色约 56%，左图约 18%。到 32 px，笔筒底部与桌面粘连，左图的独立轮廓更容易辨认。**最终图标形态及 2048×2048 规格均暂缓签收。** [冻结验收条件](review/FROZEN-REVIEW.md) · [尺寸和颜色扫描](review/image-measurements.json)

![第一次实付的原生画布](paid/03-final-canvas.png)

## 回测

`quote/` 为无收费官方询价，`paid/` 为实付回执和原件。两个本机分支校验实际 2048 与 1920 两种情形。后者会标记尺寸不符并保留实际 PNG，同时校验授权不符时拒绝提交。已移除账户余额与认证信息。

```bash
KIGU_REVIEW_ARCHIVE=/path/to/review-assets KIGU_TEST_PYTHON=/path/to/qa/python \
  bash fixture/run.sh /path/to/clean/ComfyArt /path/to/new-evidence dry-1920
```

运行前准备现有 Chromium 与 Playwright 测试依赖、C 编译器和可写的 `/dev/shm`。默认回放限定本机回环。尺寸诊断脚本另需 NumPy 和 Pillow。
