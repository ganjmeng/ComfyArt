# KIGU Before native supplier fixture

Run `bash run-loopback.sh` to replay the bound JPEG over a loopback-only HTTP fixture with an empty environment. The test uses the archived After JPEG at the path set by `KIGU_TEST_SOURCE`. `KIGU_TEST_REPO` selects the ComfyArt checkout and `KIGU_TEST_PYTHON` selects its test interpreter. The suite writes `transport.xml` and `transport.log`.

`install_quote_only` permits the single Seedream v4.5 Edit USD price request for `2048*2048` and one counted reference. It records the one price attempt before forwarding. The native Cancel capture supplies the receipt consumed by `verify_cancelled_quote`. Official mode requires the SHA-256 of the approved receipt.

`ReleasedOneReference` uses the same pending quote and native Start checks as the guarded After fixture. The coordinator can review `review-ready.json` and copy its exact JSON object to `release.json` before sending the bound native Start. The fence decodes the sole multipart JPEG, verifies its bytes against the archived After hash, rechecks the exact price and unchanged opening balance, then records and forwards one upload. The edit body includes the approved prompt, square size and only the just-uploaded URL. Result polling is bound to the accepted task. The final read of the wallet in the native replay should account for exactly the verified quote.

`attempt_status(marker)` reads durable local evidence. An attempt with no corresponding accepted record means the supplier outcome is unknown and the marker prevents replay. The ledger omits source paths, provider upload URLs and credentials. A generation-accepted record contains the one sanitized task ID.
