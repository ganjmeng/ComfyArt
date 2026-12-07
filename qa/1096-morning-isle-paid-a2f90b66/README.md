# #23 晨屿咖啡首张实付三方向板

沿用 #911 冻结同一简报与原生 A/C/A 实答。Lovart 历史支出 15 积分，原板 1344×2016。受控 ComfyArt 候选 `a2f90b66` 用 #1207 共享续租，前端产物与 #1096 精确 Draft 相同。一个官方 WaveSpeed Flare Text-to-Image 2K、2:3、无参考图原生 Start 和一个生成任务。供应商报价复核、Usage 和钱包差额均为 **US$0.09**。 [官方报价与续租回测](../1096-morning-isle-official-a2f90b66/README.md) · [实际付费与画布回执](paid/live-receipt.json)

![Lovart 三方向板与 ComfyArt 第一次实付原图](review/morning-isle-comparison.jpg)

**视觉 HOLD，首阶段交互通过。** 两位独立审阅确认右图的清爽海风质感，以及顶部、底部左右对置的视线安排。本次文案只覆盖 6/12 组。A/C 有产品和品牌字文，缺主标、副标和「立即尝鲜」。B 的四组文字清楚，缺场景中的产品，无法验证三案包装一致。A/C 的金黄色液体偏像果饮，Lovart 的深琥珀更容易读成冷萃。左右比例同为 2:3，Lovart 三案都有独立的产品和完整文案。 [原件比较规则](visual-review.json) · [逐张原件 SHA](review/originals.json)

![原生画布的一张方向板和零预选 A、B、C、D](paid/03-board-direction-pending.png)

本次 1568×2352 供应商 PNG 与画布 SHA-256 相同，`ee9f6ed74c9c2bccc0d70cef4845dc64b350058779d37ceca60cb1acc86bcd18`。一张方向板后 A/B/C/D 均零预选，零第二报价和独立 21:9 终稿。首价及点击 Start 后的复核价一致，零媒体上传。 [实际原件](paid/supplier-original.png) · [单任务记账](paid/supplier-ledger.jsonl) · [浏览器 JUnit](paid/browser.xml)

首轮提示通过整板共享一组文字约束，构图用留白描述。下一次用每格明确的四组文案和同一产品约束，将横幅安全区留在完整排版之后。新配置依然走同一技能流程、模型和一张方向板范围。 [首轮冻结计划](../offline1096-3a03-banner/REPORT.md) · [补测提示](fixture/next-pass-prompt.json)

零费回放用实际供应商 PNG 作为固定响应，在同一源码走一次原生 Start。显示原始尺寸和同一 SHA，方向仍保持零预选。首次未达标视觉证据可随每次发布回归重用。 [回放回执](replay/one-image-receipt.json) · [按三方向审图](replay/negative-visual-review.json) · [本地回放脚本](fixture/run.sh)

回放输入时设置 `BOARD_ORIGINAL_FILE` 指向付费 PNG，给脚本依次传入精确工作树、冻结浏览器夹具目录、新输出目录与 `scenario-heartbeat-archived-original.json`。提供已安装项目测试依赖和 Chromium 的环境。 [冻结夹具](../offline1096-3a03-banner/REPORT.md)

第二轮把产品和四组文案补齐到每个方向，三案图文经复核。瓶标仍有未经确认的图形和容量。 [修正版双侧真图](../1096-morning-isle-paid-structured-a2f90b66/README.md)
