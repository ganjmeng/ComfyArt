# #1210 original Gate and preset fixture correction

The [first exact Gate on d967c580](https://github.com/ganjmeng/ComfyArt/actions/runs/47952905984) failed with 34 normalized nodes. Seventeen matched the historical baseline. All 17 added nodes came from the same #978 Rolldown fixture. The local exact source reproduces the bundler's missing freeSpot export before any template assertion runs.

The [official receipt](exact-candidate.receipt.json) verifies the ZIP SHA, CRC and the exact source, tree and frontend bundle. The [local bundler log](preset-bundle-red.log) names the missing mock export. The fix restores the fixture's import contract and leaves product code and dist unchanged. All 23 #978 tests passed locally on the amended source. The [hosted rerun pins af552455](https://github.com/ganjmeng/ComfyArt/actions/runs/47955842577).

The [rerun attestation](exact-fixture-rerun.receipt.json) verifies all 17 #978 fixture failures disappeared. The same 5 UNIT and 12 E2E historical cases still fail. The exact rerun exited 1 with no newly introduced failed nodes.
