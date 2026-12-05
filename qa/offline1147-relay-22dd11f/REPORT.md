# Browser command reply loss

The tests use ComfyArt `22dd11f`, a scripted model and loopback WaveSpeed. Real spending was US$0.

- [Chromium warning](notice.png) and [observed request count](notice-evidence.json) come from a live local canvas. One request reached the mock provider. The test intentionally dropped the corresponding browser completion reply. The UI reported that generation and billing were unconfirmed.
- The shared dispatcher records unknown billing at the first response. A different tool call ID for the same frame and a late completion reply did not cause another submission or a duplicate usage event. Losing an already-sent reply and having no tab before sending are distinct cases.
- The multi-stage regression now submits the preview and all four approved finals. A completed implicit approval cannot pay for a different frame. The next frame requires its own Start, and Cancel sends nothing.
- [241 offline regression cases](relay-pytest.txt)
