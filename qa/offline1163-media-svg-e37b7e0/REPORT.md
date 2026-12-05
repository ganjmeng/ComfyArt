# #1163 offline skill media and SVG canvas fixtures

Base `9db927553255a86a232e4efd698da977db7cac9e`. Media candidate `211c436cc826f3a2b418c5996f838ea8d9685607`. Combined media/SVG candidate `e37b7e099410574ef5e6f8fbb4ed8ac72343d8ed`. The historical outcomes come from the exact #1154 full-checkout offline gate on `d734580458747bfc02253facc65b2feb16bedcb3`.

| Test surface | Prior affected cases | Browser checks |
| --- | ---: | --- |
| #644 Thumbnail | 2 | Exact pinned thumbnail URL, decoded 1600×898 image, composer integration |
| #494 Skill cards | 4 | Exact pinned cover/video URLs, decoded stand-in artwork, categories and bookmarks |
| #541 Yingzao | 1 | Decoded 1536×2048 example, no cropping, preserved stage geometry |
| #748 Motion poster | 4 | Both exact clip URLs, native playback after hover, decoded 1112×834 and 720×1280 video, per-template form selection |
| #541 Negative control | 1 new | A 1600×898 image at the same pinned portrait URL trips the decoded-size assertion in the same layout |
| #826 SVG canvas | 1 | Real local Tldraw canvas shows transparent, preview-failed, and rejected states, including exact SVG download bytes where available |

## Media provenance

The current checkout contains the same three WebP blobs as the public pins.

| Asset | Public commit | Git blob |
| --- | --- | --- |
| Thumbnail cover | `15e9bdad271dc2cb0ac1a1c8621927c161ca9299` | `9823e26d4b43cafa148830a15e7a289579b03962` |
| Yingzao example 01 | `b84ab51b402b2e2ef0102c5b97d7bca8f41ea0a1` | `99a79445ee05fed7272663883423d52aaaf0652f` |
| Yingzao example 02 | `b84ab51b402b2e2ef0102c5b97d7bca8f41ea0a1` | `70f1930943fabee56a2e04891db8f98e58825807` |

The standalone poster cover comes from the repository’s local artwork. The style-transfer cover and two motion clips are synthetic. The media test intercepts only complete, immutable asset URLs and checks browser decoding independently of the served bytes. Browser evidence for these stand-ins covers rendering, geometry, and playback. Public CDN availability and the appearance of the remote originals remain outside this offline validation.

The SVG browser exercises the local raster admission and the real canvas components. The strict renderer isolation gate is separate and remains blocked by the host namespace/filesystem capabilities recorded in the prior gate. No production code or production asset was changed. The checks used loopback networking and made zero real provider calls.

## Verification

At the exact media commit, the four revised test files ran as a whole in offline Chromium with **37 passed**, zero skipped, zero failed. The separately selected set reproduced the coverage for all 11 historical media failures and the new negative control with **12 passed** and four unaffected packaging parameters deselected.

At the exact combined commit, the same focused media cases passed again with **12 passed** in 75.79 seconds. The SVG canvas and fixed-port/shared-path audit both passed in 10.94 seconds. The combined result was **14 passed** with zero failures and zero skips. The four unselected packaging parameters are covered by the 37-case media run. All screenshots below come from the exact combined commit.

The browser runner constrained host resolution to localhost and added a loopback-only connection guard. Pytest invoked `tests/test_e2e_regression_644.py`, `tests/test_e2e_skill_cards_494.py`, `tests/test_e2e_skill_modal_541.py`, and `tests/test_e2e_skillrun_748.py` together for the whole-file check.

- [Whole-file media log](media-full.log) and [historical node comparison](media-full.tsv)
- [Focused media log](media-targeted.log)
- [Combined candidate media log](combined-media.log), [SVG log](combined-svg.log) and [historical node comparison](combined-nodes.tsv)

## Chromium evidence

- [#644 Thumbnail](thumbnail.png)
- [#494 Style Transfer card with stand-in](style-transfer.png)
- [#541 decoded portrait](yingzao-portrait.png) and [same-URL landscape negative control](yingzao-wrong-landscape.png)
- [#748 Poster Animation](motion-poster.png) and [First-to-last Frame Animation](motion-transition.png), both taken after native playback advanced
- [#826 transparent SVG](svg-path-preview.png), [downloadable SVG with failed preview](svg-preview-failed.png), [rejected SVG](svg-rejected.png)
