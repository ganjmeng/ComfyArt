# QA offline recheck of #1240 at 0496c059

Exact checkout `0496c05947528e12dad9388a7e0207c5f5aded4f`, tree `818aeb4aceea8e631cedded4fcfcf55755a81fc5`, dist `74eeb0e962791f574403406a42ffd0656e87277d`, clean.

Offline fade used `SONA_PRODUCT_PHASE=fade SONA_GRADIENT_TOOL=add_gradient_shape SONA_PRODUCT_DRIVER=mcp`. The default composer replay and the inset live WaveSpeed replays were not run.

The unmodified archived assertion requires the restored baseline PNG to be byte-identical to frozen-scale. On this machine the restored baseline is `a76840f778c76381f9bc29f1871591274a0d1c3e62bed3ba5f5ea0d58dfa2967`, while frozen-scale is `87eb9b01a082a583cf199858dd1db29ab1ee2c088f71e565a776215da1f294f4`. The photo rectangle is pixel-identical. The 6905 differing pixels are text raster, from Chrome 157.0.8103.78 versus the archive Chromium.

The diagnostic copy recorded that baseline mismatch and continued. It also waited for the saved document, because the baseline and revised exports share the same view URL and the first saved snapshot still had divider opacity 1. After persistence, divider opacity was 0 and three linear gradient shapes matched the approved fade geometry.

Local fade export and the toolbar export after reopen are both `8112e9631e0f3ee98f2107dbe82517c35fe5a4d1e74a2a13bfeed5813cb3e571`. The pixel delta from the local restored baseline to the local fade is identical to the archive delta from frozen-scale to frozen-fades. Product core is unchanged. `provider_usage` is empty. The only provider HTTP records are `GET /v1/models`, including 401 responses to the dummy binding. No chat completion was sent.

Repository checks on the same checkout: gradient cases in `tests/test_local_canvas_tools.py` 25 passed, 21 deselected; `tests/test_native_artboard_export_1226.py` 7 passed.

Inset archive files match their delivery proofs and are pinned to `0496c059`. Warm and neutral insets leave a 28px right margin at 1x. Those live replays were not rerun.
