# ACP direct MCP authorization reproduction

Tested the Hermes and DeepSeek Harness ACP subprocess protocols against the local ComfyArt HTTP MCP endpoint. The browser and supplier responses were simulated at the relay. No supplier request or actual spending occurred.

| Adapter and mode | Observed behavior |
| --- | --- |
| Hermes Auto | Two browser dispatches for the same frame after a structured unknown result and a new request ID. |
| DeepSeek Harness Auto | Two browser dispatches under the same conditions. |
| Hermes Ask | Cancelling Run produced zero dispatches and blocked a repeat for the current plan item. |
| DeepSeek Harness Ask | Cancelling Run produced zero dispatches and blocked a repeat for the current plan item. |

The MCP tool list currently offers generation without the shared planning quote tool. Adding the external adapter should preserve its existing Ask-mode consent and price threshold. Approved rows, pending frame reservations and Usage should share the internal RunContext and atomic SQLite operation. A new authorization needs a server-recorded Start response. A retrying request ID provides no payment authorization.

The [four reproduction results](acp-pytest.txt) validate the observations above. The red-to-green acceptance suite remains pending.
