# #1196 local compatibility checks at `5c85bbb9`

The 345 targeted tests cover tool request/quote routing, pricing, current-turn references and the queue, guard refusal and MCP compatibility, chat attachments, reference dedupe, skill handoff, and packaging guard flows. The two `test_fullapp_packaging_upload_card_reject_and_valid` Chromium cases passed in Chinese and English. They assert an actionable `missingSkillParams` response with `submitted=false` and `charged=false`, zero provider submits for the refused request, and a successful mock submission on a new call with the correct reference.

Both runs used the product source of commit `5c85bbb9d6dd6eb23ae21efac69ed712351bf614`, tree `3016f2642f99938105c87a32abcdc87c07ad58eb`, and committed dist `b6054dd78485c72025f73d800a164dc00e3fa741`. The browser test ran against the identical source immediately before that commit. The Python run was on the committed tree. A fresh isolated home, project's `GATE=1` and a socket shim restricted tests to loopback. There were no live providers and no newly generated paid media.

- [345-case Python JUnit](reference-5c85bbb9-unit.xml)
- [Two-case browser JUnit](reference-structured-packaging.xml)
- [Earlier failure with the same build](../bca5e579/SUMMARY.md)
