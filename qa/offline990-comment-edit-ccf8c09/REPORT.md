# Point-edit payload and canvas paste-back

Both screenshots came from local Chromium at `ccf8c09`. The equivalent patch is `b1c53f3` on the #1152 branch. WaveSpeed was simulated on localhost, with zero real provider requests or charges.

- [Before the edit](before-edit.png) shows the chosen source on the canvas. The recorded mask input is point (256, 256), label 1.
- The quote lookup and edit submission both used `1:1 / 1k`. The mock received the route `openai/gpt-image-2.6-sunburst/edit`, without the locally computed mask.
- [Paste-back](paste-back.png) shows the edited area in red. The test verified that a pixel outside the mask retained its original RGB value.
- [Request and pixel assertions](evidence.json)
