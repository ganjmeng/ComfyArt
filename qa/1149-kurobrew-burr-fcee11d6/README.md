# KuroBrew 磨豆机刀盘的单张实付补拍

固定候选 #1149 `fcee11d612f474a4b8d862c7b3c6b27e6d2f5c95`。保留历史锚点和成功画面，本轮只补一个 1:1 细节角色。唯一参考是历史实付磨豆机竖图，1440×2560，SHA-256 `b1f7b78da81ff1eaac44659a77e0259adf87e3b640a52438234ede1b29ccfd15`。构图要求只移开底部接粉杯，同一画面同时看见金属锥形刀盘、切削齿、外齿环、哑黑机身滚花和原字标。

官方询价一行并原生 Cancel，未上传或提交。实付一次 Start、一次引用上传和一个 Flare Edit 2K 任务。四个核对点均一致，分别是报价行、应用 Usage、供应商余额差 US$0.1035 和任务的完成记录。原件 1920×1920 PNG 与原生画布下载相同，SHA-256 为 `ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498`。本系列 WaveSpeed 媒体累计 US$0.6075，含历史锚点与四张续图。此轮规划走本机冻结回答。原始钱包前后余额已从发布回执移除。

![同产品竖图、旧特写和新真图](paid-comparison.jpg)

两位独立审阅者通过了本张的刀盘角色。银色锥形内刀盘、螺旋切削齿与带齿外环可辨。黑色机身、菱格滚花、曲柄和 KuroBrew 字标与同源竖图连贯，局部滚花显得更细，旋钮在近景偏大。限定为商品美术表述。双语网页、技能从正常入口的自动布局以及正式签收仍须各自验收。

![原生画布上的参考与付费交付](paid/03-two-canvas-images.png)

## 回归与账务

`quote/` 为官方零收费询价，`paid/` 为唯一付费原件、报价、实际生成请求、任务账务和画布验收。生产凭据从本机保护文件读取。默认回放是隔离回环，无供应商调用。

```bash
export KUROBREW_PAID_ARCHIVE=/path/to/review-assets/qa/1149-kurobrew-four-paid-74cbd378
KUROBREW_BURR_REPLAY_PAID=yes bash fixture/run.sh /path/to/clean/ComfyArt /path/to/new-results dry
```

便携版夹具可直接重放这张付费原件。它先核对发布收据中的真实任务与 SHA-256，再让本机供应商替身返回未经重编码的原图。付费证明和离线回放分别保存。
