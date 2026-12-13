#1214 · 同图文字间距盲评

Astra 6.3 和 Sol 6.2 按相反顺序看 768 × 1024 匿名导出，均选 **J、W**。左对齐版采用 J，图下副标和说明更像一组。中轴版沿用 W，标题组与屋顶之间的空白更充足。缩小阅读时差异较小。这轮只测组内偏好，未与 Lovart 重新判胜。

主干 d29e5253，四次独立浏览器导入单版 ZIP。脚本读取资源，调用原生画板工具，重新打开后工具栏 1× 下载与原生导出逐字节相同。原始照片独立保留，画板含七个子层和四组文字。无模型调用或付费生成，未验证模型自行选择优胜版。

|原版|单项调整|
|---|---|
|![R](R.jpg)|![J](J.jpg)|
|![W](W.jpg)|![K](K.jpg)|

## 复测
取[原图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/949eb135fd6818bf07f81aa0b8223f306c5afbf7/qa/911-identity-case-inputs/yingzao/yingzao-dihua-reference.jpg)和[简报](https://raw.githubusercontent.com/ganjmeng/ComfyArt/ca7a02a64ba8595c384d6e117f81490ff1287b23/qa/choice-cd9f9131/brief-zh.txt)。四个同名技能请在独立环境分别导入，使用布局参数排版，不更换字体。J.zip、W.zip 为优选，R.zip、K.zip 为对照。归档下载后可还原本地文件名 dihua-layout-study.zip。results.json 记录 ZIP 及 1536 × 2048 PNG 的 SHA256 和相对原版的像素变化边界，右下界不含。

以灰度小于 120 的文字墨迹行计，R → J 仅说明 y 1845 → 1817，图下两行间空白 87 → 59 px。W → K 仅副标 y 462 → 480，主副标空白 44 → 62 px。两张旧版导出 SHA 与 #1278 相同。设计评审为 AI 意见。未对用户阅读速度做测量。
