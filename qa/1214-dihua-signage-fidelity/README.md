# #1214 營造 · 迪化街實拍招牌保真

**右側實付成片的招牌細節和精確尺寸仍為 HOLD，Lovart 同簡報原件待取得。** 三欄各為已凍結 CC0 實拍、1664×2224 實付模型 PNG，以及先前驗證的 1536×2048 同源可編輯排版。棚牌所在的磚牆和雨篷可定位到同一處。實拍藍牌有兩列白字，下列是可辨識的數字串；實付成片保留藍色牌面，但文字被改作無法辨認的筆畫。紅色直招大字位置和石匾三字的主要結構較接近原圖，仍可見細筆畫與輪廓變化。 [#1214](https://github.com/ganjmeng/ComfyArt/issues/1214)

![CC0 實拍、實付模型與同源原生版的三處街屋細節](dihua-three-signs.jpg)

## 來源與同案邊界

| 角色 | 凍結來源 |
| --- | --- |
| 雙側共用的照片 | lumoplank 的 CC0 迪化街實拍，實際上傳 JPEG 為 2400×1800，SHA-256 `395aae43…`。 [凍結輸入與完整許可](https://github.com/ganjmeng/ComfyArt/tree/949eb135fd6818bf07f81aa0b8223f306c5afbf7/qa/911-identity-case-inputs/yingzao) |
| ComfyArt 實付模型 | WaveSpeed GPT Image 2.6 Flare Edit，單次任務 `8604b816…`，原付 US$0.1035。原件與畫布 PNG 同 SHA-256 `6edf768a…`。 [成片與原生回執](https://github.com/ganjmeng/ComfyArt/tree/779c74dad10e7a6929bdb4f794305c9dcb328444/qa/911-identity-case-inputs/yingzao/paid) |
| ComfyArt 可編輯同源版 | 四組繁體文案、照片形狀與畫布上的獨立實拍共用同一資產。整幅按比例放入 `[104,555,1432,1551)`，重開 1× PNG 同 SHA-256 `668b0e89…`。 [原生畫布截圖](https://github.com/ganjmeng/ComfyArt/blob/66937cf4e45b57483de34186427d913b2ac172ac/qa/911-identity-case-inputs/yingzao/editable/03-native-final-reopened.png) · [導出與證據](https://github.com/ganjmeng/ComfyArt/tree/66937cf4e45b57483de34186427d913b2ac172ac/qa/911-identity-case-inputs/yingzao/editable) |
| Lovart 對照階段 | 凍結 671 卡的元資料查核找到兩張需圖片的近緣卡。City Architectural Field Archive `2pv4e5kg0fsw` 可重構建築；Photo to RISO Editorial Poster `2pacb1eevqww` 共有七張 1536×2048 的示例尺寸記錄，版式只留一半實照。待補同一實拍、同一四組繁體文案和單張 1536×2048 交付的項目輪次與可下載原件。 [近緣卡公開回執](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/911-lovart-related-card-provenance-20261208/receipt.json) · [本地摘錄](lovart-frozen-cards.json) |

## 可重算核對

腳本校驗三個影像和兩個歷史回執的 SHA，根據原生照片形狀的坐標映射三處細節。以獨立 Pillow 雙三次縮放產生 1328×996 參考，原生照片全區的 RGB 通道平均絕對差為 2.355／255，P95 為 9；藍牌近景平均差為 4.108／255，P95 為 13。原生使用同一資產由回執校驗，這兩個差值衡量縮放後的像素近似。實付成片各處為手工定位同一實物所作的局部審圖。此次零新生成、零供應商呼叫、US$0。 [機器回執](receipt.json)

把三個凍結原件與兩個回執放入同一資料夾，分別將原生回執命名為 `evidence.json`。本地環境需要 Pillow、NumPy 及 Noto Sans CJK。PNG 原件與既有截圖均在各自的歸檔提交。

```bash
python3 -B verify_signage.py /records/yingzao-dihua-reference.jpg \
  /records/yingzao-paid-original.png /records/yingzao-editable-1x.png \
  /records/evidence.json /records/yingzao-paid-receipt.json \
  /tmp/dihua-three-signs.jpg > /tmp/dihua-signs-receipt.json
cmp receipt.json /tmp/dihua-signs-receipt.json
```
