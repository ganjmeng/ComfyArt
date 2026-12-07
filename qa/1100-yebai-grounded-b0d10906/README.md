# #25 野白电台固定虚拟人物补测

冻结原简报、A/B/C 方向、两轮原生答项和无来源条件。第一轮的规划文本没有把已确认的年龄与人物外观逐行带给生成工具。补测使用同一个共享工具，三行都包含约 30 岁、写实男性、固定脸部及服装特征、字标和封面文案。Auto 会识别为 Recraft，受控实验通过已有 `model` 字段明确使用首轮同一 Flare 2K / 16:9 档位，保留原三条提示词的字节。 [首轮实付反例](../1100-yebai-paid-b0d10906/README.md) · [补测固定提示](fixture/creator-corrected-plan.json) · [显式模型与报价](fixture/corrected-plan-review.md)

一次原生 Start 三行、三次供应商任务、无上传，实际费用 US$0.27，两个版本共 **US$0.54**。四次官方价格 HTTP 中有一个共享预报价与三个提交前重查，三条 Usage 与钱包账务都一致。三张实际原图均 2560×1440，与各自画布文件同 SHA，与精确 Lovart 16:9 范围对照。方向卡显示 A/B/C 且零预选，提交按钮不可用，第二阶段未报价。 [补测正式询价后取消](preflight/evidence.json) · [真图与真实扣款](live/evidence.json) · [原件索引和摘要](reference/direction-originals.json)

![Lovart 左列与 ComfyArt 补测真图右列三案](reference/yebai-direction-comparison.jpg)

双审确认 **同一虚构男性的视觉连续性有可信证据**。短黑侧分发、脸部轮廓、橄榄机能外套和灰肩带连贯，A/C 有可对照正脸，B 斜侧脸现在清楚。三案中英字标和「城市微徒步 · 下班后的三公里」可读，头像、横幅、封面样片齐备。A 是白天地图纪实，B 是夜蓝与琥珀胶片，C 是留白和随身装备。原有第三方品牌干扰已清掉。

**独立配色板待补。** A 有明确五色样本，B 有夜蓝琥珀视觉用色但没有清楚的独立样本条，C 仅两块小色样，与原版的完整配色板还有差距。人物和文案局部通过，整套仍 HOLD。这里审查阶段一方向板，正式独立资产保持未生成。 [验收原票](https://github.com/ganjmeng/ComfyArt/issues/1099)

![修订三板落盘后，原生方向选择仍为零预选](live/03-boards-direction-pending.png)

使用三张供应商最终原件的本地原生回放 1/1 通过。一次 Start、三次回环生成、零上传，逐张验证画布 SHA，零外部请求和费用，停点保持未选方向。 [零费回放](replay/evidence.json) · [JUnit](replay/browser.xml)
