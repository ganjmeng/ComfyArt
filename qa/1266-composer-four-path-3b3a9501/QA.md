# QA #1266 final Composer four-path replay on `3b3a9501`

Verdict: **FAIL on failure-card copy**. The four placement outcomes match the slot contract, and the in-page anchor stays on the original document. The three rejection screens still show the internal slot instruction in red, so this tip is not accepted for slot sign-off.

Pins:
- source `3b3a9501ba7a81e903119369b84a3611ae765f9e`
- tree `20b0012ca1d57f305f36ea513a8ae603efd23111`
- dist `f9d6a49945c478717a7b8a9d667701a147f4cedb`

Scope: actual Composer replay, loopback model, archived paid originals, supplier spend `$0`. Precursor `ea7ecbf8` screenshots, old tip `52196d36`, and official `$0` GATE_EXIT=0 are not this result. #1265 is not included.

Harness note: review-card thumbnails on this tip are `blob:` object URLs. The archived fixture required an owned `/view` URL and stopped before answer submission. This run hashes the blob bytes and still compares sha256 and pixels to the archived A/B originals. Later placement, rejection, copy, and anchor assertions were not weakened. `KURO_TMP_ROOT=/tmp` so the loopback preload is not loaded from noexec `/dev/shm`.

| Path | Placement | Failure-card body | Internal instruction visible |
| --- | --- | --- | --- |
| wrong A | rejected before placement; persisted HTML shapes 0; live HTML shapes 0; tool `reviewed_html_refused` reason `slot` | `The reviewed image did not pass verification. No webpage was placed.` | yes: `Use one static img per reviewed slot with data-comfyart-slot and its selected original src, without srcset.` |
| missing slot | rejected before placement; persisted 0; live 0; reason `slot` | same refusal body | yes, same internal sentence |
| missing binding | rejected before placement; persisted 0; live 0; reason `binding` | same refusal body | yes: `Use the current approved HTML review bindings and their named image slots.` |
| B positive | placed; receipt option `b`; sha256 `ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498` | `Placed the webpage with the verified image.` | no |

`Delivered 6 results; still missing` is absent on all four paths.

B preview and cold reopen:
- preview 390 and 320, and cold preview 390 and 320, grinder-burr sha256 is the selected B original `ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498`
- native and cold `#grinder` anchor: before `blob`, after `blob`, fragment `grinder`, protected document retained, same protected URL, verified B still visible

Spend: supplier quote calls 0, media uploads 0, jobs 0, new supplier spend `$0`.
