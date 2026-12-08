# #1211 and #1212 exact Gate receipts

Both candidates have the same five UNIT and twelve E2E failures as the historical main baseline. There are no new or missing failing identities. Gate exited with status 1 for those 17 cases. TypeScript, build, and all 462 Node unit tests passed for both candidates.

| PR | Source | UNIT pass / skip | E2E pass |
| --- | --- | --- | --- |
| #1211 | f6bb5d05 | 6520 / 26 | 202 |
| #1212 | 5bd01750 | 6516 / 26 | 202 |

The [paired receipt](paired-exact.receipt.json) identifies the [official Gate run](https://github.com/ganjmeng/ComfyArt/actions/runs/47956718118). The individual [cutout receipt](1211-exact.receipt.json) and [export receipt](1212-exact.receipt.json) record the source trees, archive SHA‑256, CRC and normalized failing test identities. The new physical export-scale Chromium test is covered by the earlier focused browser run. The original E2E selector excludes its test filename.
