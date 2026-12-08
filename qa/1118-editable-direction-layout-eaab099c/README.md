# LinkedIn direction-board native layout prototype

The paid #37 reproduction did transmit both hard visual requirements. The case, quote tool arguments, submitted tool arguments and actual provider POST all carry the same 900 character, 928 byte prompt, SHA-256 `0d6e9b95ff3805da4e31b6e7d7aaecec88bb656beb5a8e51c5ecfa248833a68e`. It contains “exactly three … 4:1 panoramic banner previews” and “no drawn avatar, no portraits, no interface chrome”. The provider body contains `size: 2048*1536` and `prompt`, with zero references. `update_plan` records a stage label and status and assigns the paid guard's active plan item. Qwen's shared prompt cap rejects over 2800 characters. Neither truncates the submitted prompt. A 300-character `get_canvas` preview is presentation only.

The paid asset is held for three invented portraits and preview proportions around 5.5:1. Those constraints are interior composition properties of a free-form raster. The provider's exact request size controls its outside canvas only. Mentioning “LinkedIn profile avatar” may have prompted the invented portraits despite the prohibition. There is no proof of that causal interpretation from one output.

Use a single editable **2048×1536** outer artboard, three deterministic **1856×464** panel bounds, and editable title/role/value proposition layers. Native `create_frame`, `add_shape`, `add_text`, `update_shapes`, `get_canvas` and `focus` suffice for the source-free abstract prototype. The lower-left panel regions stay blank, and the right text is never synthesized by a media model. Use one role's geometry to render an independently confirmed final; a style/text change in another panel need not affect it. A reusable flow can accept the panel layout and text as data. Later optional generated textures belong only in their own validated layer and must preserve consent for figurative imagery.

For exact raster size, shared `src/compose.ts` already uses `pixelRatio: 1` with the native export helper. This fixture validates that same local renderer setting without opening Compose's paid edit path. The current Artboard dialog 1x PNG is separately observed as 4096×3072 on this plain artboard because Tldraw defaults the bitmap ratio to 2. An exact-size export caller needs to pass the explicit pixel ratio. This report does not change that UI.

```bash
root=/workspace/scratch/comfyart-1118-structured-layout
checkout=/workspace/scratch/comfyart-1118-native/main-merge/ComfyArt
BOARD_LOOPBACK_C=/workspace/scratch/comfyart-911-frozen-evidence/qa/product-packaging-native-befc01b/fixture/loopback.c \
BOARD_QA_PYTHON=/workspace/.comfyart-test/bin/python \
BOARD_TEST_PYTHONPATH=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages \
bash "$root/run.sh" "$checkout" "$root/fresh-run"
```

The reusable guide fix is independent local child `bd9e9437f68dd94c645fa3d5c0a7ad1dc2fdf4f5` atop `eaab099c`, with unchanged dist. It lets fixed-image restrictions apply only to fixed-image paths and instructs agent-planned flows to obey their active skill's stages and wait for decisions. It introduces no skill-specific runtime.

![Lovart actual board, ComfyArt paid board on Hold, and zero-cost prototype](evidence/three-way-layout.jpg)

The native prototype persists nine editable copy layers and reopens with the same IDs. The pixel check covers the interior of the lower-left safe area with a two-pixel edge margin so the anti-aliased panel border is excluded. The paid output remains on Hold and the prototype is evidence of layout tooling rather than live model aesthetics or final banner delivery.

- [Exact paid prompt-chain verification](evidence/prompt-chain.json)
- [Native layout proof](evidence/receipt.json)
- [Native canvas and original-resolution export](evidence/board-2048x1536.png)
