# #14 style-reference native replay

Chromium ran against clean ComfyArt `bca5e57918c28fb711b1069fa1884f64fb7d0d5a`, tree `be27816056443368daf7408a6a9d76ea1bc92762`, dist `b6054dd78485c72025f73d800a164dc00e3fa741`. One test passed in 7.63 seconds. The real composer, Local agent, MCP, approval, supplier adapter and canvas ran in an isolated temporary home with loopback networking. The planner replies were scripted. The exact localhost `/api/v3/model/price` response used the historical recorded charge of US$0.1035 as fixture data. The loopback supplier served the original ComfyArt output from the historical evidence archive. This run incurred no supplier spend and measured workflow behavior, original byte lineage and rendered delivery.

- `01-style-reference-prepared.png` shows the reference shelf, newly uploaded picture, editable role note and composer attachment before Send. Canvas contains zero media shapes and there are zero media submissions at this point.
- `02-one-native-style-quote.png` shows an exact one-line 11-credit confirmation, below the 50-credit ordinary threshold. The card says each paid generation in the skill requires confirmation. It displayed after one Flare/Edit price POST with 2K, 3:4 and one reference placeholder, with zero uploads and zero generation POSTs. The browser approved it once, receiving HTTP 202.
- `03-style-output-canvas.png` shows the one decoded 1664×2224 placement from the archived original. The crane reference remains in the shelf. The displayed output was previously generated and paid for in the archived #1077 run.
- `receipt.json` records one `loose:0` attachment, the role note and `style` on both media tool calls, one multipart upload whose SHA-256 equals the original, one loopback submit, request order, exact price fixture request, native browser HTTP results, vendor prompt hint and downloaded canvas PNG identity. The fixture uses the frozen original brief and historical agent prompt, with the role note entered as a separate reference preparation step. This does not measure unprompted model routing or styling quality on the current revision.

In the current workspace run `./run.sh /workspace/scratch/comfyart-14-shelf-replay/native-reproduce` from this directory with loopback TCP available, a fresh output path and more than 74,000 KiB disk free. The hard-coded paths in `run.sh` point at the tested layout. Preserve these inputs when moving the fixture to another workspace.

| Input | SHA-256 |
| --- | --- |
| `/workspace/scratch/comfyart-14-freeze/CASE.json` (also in this package) | `ee3fa00b8f825749ca6de586a55c91234e681fee6a4ccdf649732020fe8d6796` |
| `/workspace/scratch/comfyart-41-reference-panel/fixture/reference_panel_replay.py` | `8de715b5a2835fbf5250e23035d19144e92fe530ef744d3f7b6fdc67a68545e1` |
| `/workspace/scratch/comfyart-41-current-replay/replay.py` | `acb9b96847e16119be31d1300a3007186ca0b731c9c36c01323ef789765f80d2` |
| `qa/product-packaging-native-befc01b/fixture/loopback_fixture.py` in the frozen evidence checkout | `8bfb0baf34cbdf07e0bea9fe34025be978af789aedc2022497d69129b6db44a1` |
| `qa/product-packaging-native-befc01b/fixture/loopback.c` in the frozen evidence checkout | `0ba8969e984a42629e0b0d2a0122a566946554aa9df3ec5ebe1a4ee05a039ef0` |
| `911/style-transfer/style-ref-original.png` in the round-four asset checkout | `15d1991f6f50010f56fc76063b02fe774a847781b5271ceeaf220e6d7e2546e1` |
| `qa/pr1077-b8219f1f/originals/01-ws_7cf2267e0789_0.png` in the round-four asset checkout | `2d8d52b57cf93173e1ccc9a86b48309a69ed5c7698d47312491e96e05ee24dc7` |
| UTF-8 `generate_image` prompt in round-four `qa/pr1077-b8219f1f/tool-uses.json` | `1b30d7796cf3f8db5f1eeaa6e96096526a7ad9938eba1680eeb448be08ace2a2` |

The #41 helper also imports the archived crayon fixture at `qa/pr1132-f612bcb6` from the frozen evidence checkout. No crayon media was used in this replay. The round-four checkout was `3f1a0774010a2921e316491dcbda59af49df3b84`.
