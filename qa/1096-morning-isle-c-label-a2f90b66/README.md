# #23 C 案瓶标独立小裁切对照

保持已有原版方向板和 C 案瓶标的同一授权范围。在完全相同的 1568×2352 付费底图上只选 C 瓶标。原生 Inpaint 报价裁切 384×384，Sunburst Edit 为 1K、1:1，使用一个参考裁切。一次上传、一个生成任务、实付 **US$0.0585**，账单与钱包一致。晨屿含前两张方向板和上轮联合修补共 **US$0.4140**。 [前轮三处联合局部重绘](../1096-morning-isle-label-inpaint-a2f90b66/README.md) · [官方报价与取消](preflight/evidence.json) · [实付回执](live/live-inpaint-receipt.json)

![同一 C 瓶标的付费底图、联合裁切、小裁切三版](live/c-label-comparison.jpg)

**视觉 HOLD。** 小裁切产物重画了原有山海图标、附加品名和 330 mL，目标印墨仍存在。亮度边界的同口径 p90 约从 31.64 降为 27.57，远高于审图目标。真实回贴像素检查通过，C 选区外仍精确 0 变化。原始双语字标未改变。仅验证现有局部流程和小裁切实际效果，后续需要把模型可见的具体印墨逐项写清。模型只收到局部裁切图，画面没有原板上的 C 标号，蒙版仅用于本地回贴。 [像素不变量](live/pixel-invariants.json) · [纸面边界采样](live/c-paper-boundary.json)

供应商裁切结果 1024×1024，SHA-256 `0debc2e65efacc5e18b9d09b35a42ea604a1294525d856b1f9573b35baffbb5b`。应用整板 SHA-256 `ed0c740529de00ccde4554e6583fd492b5a1d8c0c15d27ec10bdf9aff811c15b`。保留此次购得的反例。 [供应商 PNG](live/supplier-crop-result.png) · [原生回贴整板](live/canvas-paste-final.png) · [原生回执](live/browser.xml)

以真实供应商裁切作回环响应，零费原生复跑逐字节复现这张保留印墨的整板。复跑既验证回贴流程，也把视觉负例固定下来。 [精确负例回放](replay/negative-replay-evidence.json)
