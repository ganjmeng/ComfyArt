# #1098 旧档位断言与最终运行

原版门禁第一次全跑发现 `test_frontend_wiring` 用源码字串要求旧逻辑直接赋值。现在这个属性先采用已批准原生路由的档位，普通视频继续使用旧模型默认。`ed06ea64` 仅更新断言以覆盖两条分支。生产代码和前端树与 `a5696f0` 相同。

最终同提交 296 项定向测试通过，1 项跳过。独立复审确认 16 个缺源分支及回执、额度、旧外部接口。Vite 两次构建得到 148 个字节相同的文件，前端树 `bd7f04ec71091a69c724d06eb642885e5afe6fce`。

[定向 JUnit](exact-adjacent.xml) · [最终原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47617922995) · [固定提交](hosted-pins.json) · [首次全跑对照](intermediate-combo.json)
