# #1226 · 指令含参考画板的双画板导出

8742e526dc9da028df2371fb584970928f23df78 干净检出，tree 5ce7aee9c413370905748dc96586df0180ff6881，dist 7351364bed6c46eb7be4e45ab30eed365c72a7c1。复用野白电台同一实付批次 A/B/C 原件和完整 UUID，同一浏览器画布提交两次原句「请把参考画板 C 保留并将两张画板 A 和画板 B 导出。导出规格为 2560×1440 1× PNG。禁止生成媒体。」回执保留带真实 UUID 的全文。[实付场景](https://github.com/ganjmeng/ComfyArt/issues/1100)

- A+B 正例完成，两张核实。
- A+C 反例在导出后暂停，只核实 A，仍缺 B。参考 C 框与内部图片的几何和属性保持一致，实际反例文件只用于校验。
- Chromium 1/1，17.10 秒。回环脚本仅控制模型选了哪两框，各 PNG 均由真实合成器生成。账务、供应商媒体报价、上传和提交各为 0。[终态与 PNG 摘要](receipt.json)

正例

![参考 C 保留，正确完成 A+B 导出](screens/correct-ab-terminal.jpg)

反例

![同尺寸的 C 未计入 A+B，核对失败并暂停](screens/wrong-ac-terminal.jpg)

反例截图保留了脚本模型先前的交付表述，真实终态卡另行标明核实一张、仍缺一张。截图中的余额是本地测试桩数字。

三张原生 1× PNG 的实际字节和 SHA256SUMS 已各自留在同级 exact-01/native-1x/，没有二次编码。三个 2560×1440 输出和各自实付源 RGB 零差，与 5f26c02 不带参考语句的回放各自 SHA 完全相同。原件合计 21,171,751 B，保留为分别可访问的本地文件。[原件清单](native-png-manifest.json)

使用真实仓库测试依赖、Chromium、Playwright 和 C 编译器。NAMED_EXPORT_SOURCE 指向实付源目录，包含 board-01.png、board-02.png、board-03.png。NAMED_EXPORT_SHARED 和 NAMED_EXPORT_LOOPBACK 指向本包 fixture 目录和 fixture/loopback.c。运行 fixture/run.sh 时依次传入检出目录、新证据目录、candidate、完整提交。脚本隔离用户目录、仅连接回环并在实际工作区保留 3 个独立 PNG。

## 原生下载文件

已保留本轮三份实际 2560×1440 1× PNG。A、B 是目标图；C 是错板反例。三个文件的 SHA-256 与上轮同 ID 的原生导出一致。 [A](native-1x/A.png) · [B](native-1x/B.png) · [C 反例](native-1x/C.png) · [摘要清单](native-png-manifest.json)
