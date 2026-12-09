# #1258 野白 B · 原生 PNG 交付核对红绿

同一个真实用户简报、同一个外部 ZIP、同一原图与补片。回环规划夹具经过真实 Chromium、Composer、原生工具、落板导出和消息终态。两版均真正导出一张 1536×2048 PNG，SHA-256 为 4677e12d2526415cd1d58f061e912182188829484c0a40d181bec0417e02678f。两个终态均从应用事件和持久消息交叉核对。外部模型、媒体请求和费用均为 0。 [原始简报](frozen-input.json) · [机器对照](comparison.json)

| 版本 | 应用终态 | 交付自检 |
| --- | --- | --- |
| eeb38879 | error | 误报 2 张待生成，落板 0、缺失 2 |
| 244d7fea | done | 原生导出 1、已确认落板 1、生成 0、缺失 0 |

![eeb38879 基线的真实导出与错误自检](baseline/terminal-native-canvas.jpg)

![244d7fea 候选的原生导出与完成终态](candidate/terminal-native-canvas.jpg)

## 本机回放

需要本包相同 revision 的 ComfyArt 仓库、冻结的原版 1536×2048 成片、外部技能 ZIP 和 1012×94 的补片。浏览器与应用只访问回环，脚本使用隔离的 HOME 和 tmpfs，验证后自动释放临时 PNG。

    bash replay.sh <ComfyArt 仓库> eeb3887955d1370b2a067c03f43f5b38f7113c69 <原版 PNG> <ZIP> <补片 PNG> <全新基线输出目录>
    bash replay.sh <ComfyArt 仓库> 244d7feac46794e8315ee98cf7ad21698a48e7a7 <原版 PNG> <ZIP> <补片 PNG> <全新候选输出目录>

预算、供应商账户与私有绑定均未进入这组回环夹具。公开截图裁掉了顶栏。

原始成片来自此前实付图的原生画板。复跑依赖原 PNG `exact-delivery-1536x2048.png`、已归档的外部技能 ZIP 和透明补片。共享自检候选跑了 315 项定向回归，使用原实答完成缺一份、错规格失败、正确回执完成以及肯定混合生成的判定。 [原始 PNG](https://github.com/ganjmeng/ComfyArt/blob/8371df8ddba49eb109d5ea3e0d1e91b0a02f583a/qa/1099-yebai-shared-anchor-eeb38879/export/exact-delivery-1536x2048.png) · [公开 Skill ZIP 和补片](https://github.com/ganjmeng/ComfyArt/tree/0d12031c54e43eefa78093ef24fdb322b8b2c875/qa/1099-yebai-editable-mobile-title-eeb38879/external) · [定向回归](focused/final.xml) · [正式离线 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48285635945)
