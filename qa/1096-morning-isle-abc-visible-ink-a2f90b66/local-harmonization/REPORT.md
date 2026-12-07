# Morning Isle A label, local compositing review

The reference is the frozen 1568×2352 board from `qa/1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png`, SHA-256 `c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781`. The native compositor at `a2f90b669d8188898140be9bc0967149b469a2b2` reproduces the true paid canvas byte for byte from the original board, browser mask and WaveSpeed's 1024×1024 response. Both experiments replay that unchanged paid response locally. The original source, native submission, mask and browser evidence remain separately archived.

The same 1,187 two-pixel crossings are sampled in all candidates. Both original pixels must be clean-looking paper with luminance above 150 and a source difference of at most 3. The ink guard identifies high-contrast or blue strokes and dilates by one pixel; its overlay and full-size crops were both inspected.

| Replay | Boundary p90 | Guarded ink pixels with reduced coverage | Visual result |
| --- | ---: | ---: | --- |
| Native paid paste | 8.42 | 0 | Pale inner rectangle visible |
| 5 px inward feather | 2.79 | 0 | Pale patch still visible at 100% |
| 6 px inward feather | 2.72 | 2 | Soft-edged patch still visible |
| 12 px inward feather | 2.72 | 290 | Old blue strokes visible |
| 18 px inward feather | 2.72 | 1,031 | Old letters and capacity visible |
| Masked gradient-domain color match | 2.79 | 0 | Paper and label pass at 800px, 100%, and 2× |

The gradient-domain prototype adds a smoothly propagated RGB correction to the supplier pixels, using the original pixels just outside the approved mask as the boundary condition. It keeps the same native mask and gives all 9,765 guarded ink pixels full supplier coverage. The original label edge, bilingual wordmark, campaign copy and the two other panels are preserved. The color tone falls smoothly from cream into the curved shadow, with no rectangular border or visible ghosting at the checked scales. Exactly 34,473 pixels changed, all inside the stored mask. This local derivative has SHA-256 `011a3ebe276a88d8abbdb1100567c9ee00ec9f08d3fec57873ca27eff8640083`. It incurred zero new supplier requests or charges. The true paid canvas remains held for its visible seam, and the local derivative is not a browser run or evidence of a shipped feature.

[Pure feather comparison at 100%](sweep-02/review-100percent.png) · [Color-matched crop at 100%](harmonize-01/review-100percent.png) · [800px panel and 2× label](harmonize-01/review-panel-and-2x.jpg) · [Color-matched PNG](harmonize-01/local-prototype.png) · [Metrics and provenance](harmonize-01/results.json)

## Reproduction

Use the pinned checkout's test stubs and local Python environment. Output directories must be new.

```bash
repo=/path/to/pinned/ComfyArt
scripts="$PWD"
source=../../1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png
paid=../A/live
export PYTHONPATH="$repo/tests:$repo/.." PYTHONDONTWRITEBYTECODE=1 GATE=1
python -B "$scripts/replay.py" "$repo" "$source" "$paid" /path/to/fresh/sweep
python -B "$scripts/harmonize.py" "$source" "$paid" /path/to/fresh/sweep/results.json /path/to/fresh/repair
```
