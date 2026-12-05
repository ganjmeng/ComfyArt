# Direct ACP image approval and recovery

Tested `6cc4e72`, stacked on #1147 `22dd11f`. Real ComfyArt MCP and bot routes communicated with local simulated Hermes and DeepSeek Harness ACP subprocesses. Browser relay responses and provider quotes used offline fixtures. There were zero real provider requests and charges.

The [Chromium card](real-acp-start-card-pass.png) renders the actual Hermes-driven pending quote through the shared React ask router. The test clicked Generate in Chromium, received HTTP 202 from the real answer route and checked that no browser command had been dispatched before the click. [Click and request evidence](chromium-start.json)

| Scenario exercised for both providers | Observed result |
| --- | --- |
| Unknown receipt, same frame with new RPC ID | One browser dispatch, one unknown usage row, existing result replayed. A new real Start permits one fresh submission. |
| Ask Run or Cancel | Run leads to a single cost confirmation. Cancel causes zero browser dispatches. |
| Concurrent distinct approved rows, user requested one image | Exactly one browser dispatch. |
| Continue with the same SQLite checkpoint | Same usage and result, no new quote or dispatch. |
| Stop while waiting for quote | Zero browser dispatches and usage rows. |
| Stop after browser dispatch | One browser dispatch, unknown billing preserved, later requests refused. |
| Previous-turn authentication context | An old header is rejected when a new ACP turn is active. |

[Observed fixture states](acp-scenario-results.json) · [247 focused offline tests](final-pytest.txt)

The change covers the direct image tool. The stacked PR awaits review, and the true provider comparison remains separate.
