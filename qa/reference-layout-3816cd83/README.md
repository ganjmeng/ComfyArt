# 网页卡片定位与参考分析

基线 0fb415e0，候选 3816cd83。适配 jtydhr88/ComfyArt 的 [410b3d76](https://github.com/jtydhr88/ComfyArt/commit/410b3d76bf52fdb66975e48cf197c3060445f1a6) 和 [784c9658](https://github.com/jtydhr88/ComfyArt/commit/784c96580feb4288aeef44f0fd01b79d77c1bf9b)。

让视口中心落在偏移的画框内，用 place_html 指定页面坐标 (1060,1080)。下图同视角，旋转前拍摄。再旋转原画框 0.18 弧度并冷开，检查 checks.json 中 point 和 reopened。补测单轴 x=0、无坐标对话归组、显式双轴。
![旧版](prior-en-position.jpg)
![新版](final-en-position.jpg)

中英文界面各从参考菜单触发风格和构图分析，检查 lang、提示语言、单图数量、备注回填。浏览器请求真实，分析响应由本地替身提供。未验证模型输出或 Lovart 成品质量。checks.json 只记录位置与通用分析请求字段。
