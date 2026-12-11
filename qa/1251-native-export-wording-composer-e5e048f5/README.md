# #1251 · e5e048f5 Composer 回放证据

这是精确检出 `e5e048f5a00d1706808d911a8cd6ef5919e13156` 上的一次本地回环规划器 Composer 画面记录。规划器只回答 `127.0.0.1` 上的脚本化工具调用，没有 DeepSeek、SONA 或 WaveSpeed 供应商调用。供应商费用为 0。

这不是 QA、产品或设计签收。导出 PNG 与已记录的 SONA 摘要 `0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6` 不一致，本轮不能算通过。

| 语句 | Composer 状态 | 导出 sha256 | 对照 0f494006 |
| --- | --- | --- | --- |
| 已保存的 SONA 指令 | done，自检 pass | `fe2d3103255dd976c85eafd732270fc601ed3b593deebd800edd6c56edf3a877` | 不一致 |
| 请导出完成的画板为 PNG。 | done，自检 pass | 同上 | 不一致 |
| 禁止生成媒体。导出成功后用一句话汇报。 | done，自检 skip | 无导出 | 不适用 |
| 点名另一块同尺寸画板 | error，自检 fail，已核实 0 张 | 工具仍导出了原画板，摘要同上 | 不一致，且不满足点名画板 |
| 原指令另加「另外请生成一张新图。」 | error，自检 fail | 无导出，生成 0 | 不适用 |

两张通过的导出与归档 `0f494006` 同为 1280×720。差异 11891 像素，范围只在左侧文字带 `[80, 54, 614, 630]`，右侧照片和投影修订区域没有像素差。开始前的画板导出 `setup-before-1x.png` 相对归档 `before-1x.png`（`daf15e91`）也是同一左侧文字带的 11891 像素。本机把 Arial 落到 Liberation Sans，没有把比较放宽。

`*-composer.png` 是这一次运行的整页画面，`*-composer-panel.png` 是同一时刻的 Composer 面板。`ab6da06a` 的截图和离线归档 `3b9a3fbf` 都不是这批画面。


## 发布说明

云端回放环境没有 GitHub 写权限，所以这批画面当时没有推上 review-assets。Engineering Lead 从本机把同一批文件发布到这里，并补了左侧文字对比图。这不是通过证据。

导出 `fe2d3103` 与归档 `0f494006` 相差 11891 像素，都在左侧文字带。右侧照片和投影区域逐像素相同。拉丁字母，包括「SONA Mini 2」、「Overview」、「Acoustics」、「Buy」、「View specs」，与归档逐像素相同。差异落在中文上，例如「概览」、「声学」、「规格」、「把整个房间」、按钮「立即购买」和「查看规格」。中文字形都在，没有缺字。叠加后轮廓不完全重合，不能把这次导出判为与归档一致。

`compare/` 从左到右或按文件名对照：`cloud-left.png` 是这次导出，`archive-left.png` 是归档，`overlay-left.png` 红色为这次导出、青色为归档，`diff-left.png` 的红点是差异像素。
