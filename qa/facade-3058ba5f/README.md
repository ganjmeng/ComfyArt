# #1214 · 立面之間

在 #1275 候选 3058ba5f 上回放。合入 a4c10f87 后产品树一致。只需 [外部 ZIP](dihua-layout-study.zip) 和独立上传的 [lumoplank 摄影原照（CC0，来源和授权）](https://github.com/ganjmeng/ComfyArt/tree/949eb135fd6818bf07f81aa0b8223f306c5afbf7/qa/911-identity-case-inputs/yingzao)。包内只含说明和版式数据。

1. 在技能面板导入 ZIP。输入框选择迪化街原照展陳。用安装 ID 枚举 resources 并以 512 为上限分页读回 layout.json，按 next_offset 拼合。核对 receipt.json。
2. 上传对应 2400×1800 JPEG。保留独立参考图，以 create_frame、add_shape、place_image、add_text 创建七个子图层。原照全幅置入，四组文案逐字检查。
3. 导出 1536×2048 原生 PNG。重启 Chromium，确认图层和图片引用，按工具栏 1× 实际下载，与旧链接和再次 MCP 导出的 PNG 比较 SHA-256。冷开会重新测量文字高度。等待图片加载后再截屏。

![旧版，带局部](original-layout.png)
![新版，冷开后](cold-settled.png)

本轮是脚本调度生产工具。布局参数由设计复核后写入外部包，未检测模型自主选版，未调用供应商。相较旧版，缩小副标题字重，移除招牌局部，保留三段连续立面。原照细节清晰度仍受源文件限制。
