# #1232 integration probe

Use main ccb9c9bb with the reviewed text and crop commits c1df90eb and 1fb68a3c. The exact source base is 1fb68a3c. In a disposable checkout apply follow.patch, copy test_delivery_gap.py to tests/ and run pytest -q tests/test_delivery_gap.py. The provisional local merge e9208662 is recorded for traceability. It is not a published release.

All three tests fail against this draft. The supplied receipt references shape:comparison at 2048×1152. A later child insertion changes the content without changing the frame size. A second scenario requests a different target and size. The third requests two boards. Every case incorrectly passes the delivery check with one file. The recorded execution uses simulated tool receipts and no model requests.
