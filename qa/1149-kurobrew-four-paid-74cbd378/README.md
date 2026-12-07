# KuroBrew 五张真实素材与画布回执

固定 Draft #1149 提交 `74cbd378a97faa655e626afdac1e5283ae80e7d4`。同题 A/B/B 对应单页长滚动首页、单方向和中英双语。沿用已经购买的 KuroBrew 双产品锚点，供应商 PNG 为 2352×1568，SHA-256 为 `a0d1a96a004868c64082add25464f0b0432976605b463d1ff7bbef8e2ec37e25`。在新会话通过原生参考入口重用锚点。每帧画幅用自然语句单独指定。共享尺寸解析在只写「四张依次为」时曾把第一比例应用到整个批次，这条旧行为仍需单独修复。

正式询价回合收到四行后自动 Cancel，零上传和零生成，费用 US$0。付费回合在核对同型号四行报价后点一次 Start，上传锚点一次。WaveSpeed GPT Image 2.6 Flare Edit 2K 提交、完成和落板各四次。每张 US$0.1035，合计 US$0.414，四笔 Usage 与供应商余额差相符。含历史锚点的 WaveSpeed 订单金额为 US$0.504，历史规划器另计约 US$0.00575648。两次本轮规划均使用本地冻结回答。回执保留支出差值，已移除账户余额。

| 实付原件 | 交付像素 | 原件、供应商回执、原生画布下载 SHA-256 |
| --- | --- | --- |
| [温控壶主图](paid/01-kettle-hero.png) | 1712×2144 | `74374ce1aa2d…` |
| [磨豆机细节](paid/02-grinder-detail.png) | 1920×1920 | `589b5841d063…` |
| [手冲场景](paid/03-pour-over.png) | 2560×1440 | `faf605b3bb87…` |
| [磨豆机竖图](paid/04-grinder-vertical.png) | 1440×2560 | `b1f7b78da81f…` |

![Lovart 五张真实图与 ComfyArt 五张真实图](real-sequence-comparison.jpg)

Lovart 左侧为 83 积分的五张原件，角色与右侧素材序列有差别。两位独立审阅者都认可右侧温控壶、手冲场景、竖版磨豆机的角色清晰。磨豆机细节能看见字标和滚花，外壳关闭，刀盘不可见。黑色材质与产品形态有一致性。Lovart 的冷暖光、材料层次和金属反光更鲜明，右侧部分画面缩小后字标对比偏弱。段落排版、可阅读的中英双语首页和正式效果签收仍待验证。冻结 Lovart 记录止于 Code ready，对照范围为真实素材。 [Lovart 原件与基线](https://github.com/ganjmeng/ComfyArt/tree/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website)

![一次批准后以锚点加四张真实图落板](paid/03-five-canvas-images.png)

## 回归

固定候选、原始 PNG、精确报价卡、Start、供应商任务和 Usage 见 `paid/`。官方零生成询价见 `quote/`。回放锁定每一张原件的角色、任务 ID、完整 SHA-256 和像素，拒绝互换任务角色。历史取证中实际使用的收据哈希保存在 `replay/paid-pixels-parity.json`。发布夹具重新计算脱敏收据的哈希，其余字段和原件哈希与历史固定清单相同。

```bash
bash fixture/paid-replay/run.sh "$exact_checkout" "$PWD/fixture/intake" \
  "$PWD/fixture/prior" "$PWD/fixture/loopback" "$PWD/paid" "$new_run_dir"
```

使用固定 SHA 的干净 ComfyArt 工作树、已有 Chromium/Playwright 测试环境和可写 `/dev/shm`。回放通过本机回环供应商适配器，不需要真实密钥。需要做新的实付时先审核实时报价和新回执路径，历史收据只应用于回放。

发布夹具本身用脱敏版收据重跑通过 2/2，费用 US$0。独立回执见 `replay/published-browser.xml` 和 `replay/published-paid-pixels-parity.json`。
