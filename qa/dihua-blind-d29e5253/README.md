## #1214 立面之間 · 同案盲评暂缓判胜

|M · ComfyArt 原生 B|T · ComfyArt 原生 A|Q · Lovart 通用 Agent|
|---|---|---|
|![M](https://raw.githubusercontent.com/ganjmeng/ComfyArt/ca7a02a64ba8595c384d6e117f81490ff1287b23/qa/choice-cd9f9131/B.jpg)|![T](https://raw.githubusercontent.com/ganjmeng/ComfyArt/ca7a02a64ba8595c384d6e117f81490ff1287b23/qa/choice-cd9f9131/A.jpg)|![Q](https://raw.githubusercontent.com/ganjmeng/ComfyArt/e73c65c2d37a57d374010eb76e9871e5ea436e56/qa/1214-pair-20261213/lovart.png)|

[同一简报](https://raw.githubusercontent.com/ganjmeng/ComfyArt/ca7a02a64ba8595c384d6e117f81490ff1287b23/qa/choice-cd9f9131/brief-zh.txt)。三张均取自已有公开成果，缩至 480 × 640，无来源标签。独立评审看原照和简报。Astra 6.3 选 T > M > Q，建议收紧图下副标与正文距离。Sol 6.2 选 M > T > Q，建议拉开主副标。两者均偏好原生版，首选有分歧。Lovart 侧为通用 Agent，未验证同名 Skill。

单独调用 GPT-4.1-mini，只给三张成品和固定问题，未给原照。首轮 MTQ 排 Q > T > M，交换后 QTM 排 M > Q > T。两次均选末位，样本不足以断言位置偏差。MMQ 正确识别前两张重复。三次均识别说明句在图上或图下，Q 位于第三时两次误报两侧留白。三次合计 US$0.0029248。此次独立评测未经过 Composer，未新增生成任务。

验收保留两版。后续优先测试字距与层级，先核对客观布局再比较审美。

## 离线复核

下载上表原文件，按顺序执行 python replay.py B.jpg A.jpg lovart.png 。原件和缩图均通过。测量画面高度 56% 到 72% 左右各 1/32 宽的灰度标准差。T 两侧均为 0，M 与 Q 均超过 40。此阈值只适用于本组画面。脚本对照人工摘录，无法重现模型推理。pins.json 为 #1282 链路基线，原海报见上表来源。

模型温度 0。每组独立请求。问题如下

三張中文建築展陳海報，依輸入順序編號1、2、3。先逐張判斷照片左右有無白邊、説明句在照片上方或下方、主標居中或靠左，再按展覽氣質、建築可讀性、留白與字級層次排序並簡述首選弱點。若構圖重複須指出。只據所見，限180字。
