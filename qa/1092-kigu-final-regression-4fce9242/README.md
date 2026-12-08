# KIGU #21 Final replay with the approved Before and After sources

The replay imports the two approved 2048 × 2048 WaveSpeed JPEG originals in After, Before order and verifies the bytes served to the canvas. The reconstructed continuation brief asks for one 2048 × 1152 static split comparison with Before on the left, After on the right, and four specified labels. The exact same brief drives the original and corrected frozen cases.

| Candidate | Browser action | Result |
| --- | --- | --- |
| `7e20216f` | Start | One synthetic output arrived. The self-check expected two and paused with one missing. |
| `7e20216f` | Start with explicit-output control wording | The same image payload and reference bytes produced one synthetic output and the self-check passed. |
| `7e20216f` | Cancel | Two distinct assets shared page bounds [263.5, 173.5, 512, 512]. Zero supplier uploads or tasks. |
| `4fce9242` | Start on the frozen brief | Both references accepted independent canvas hits. The self-check expected, generated and placed one image. |
| `4fce9242` | Cancel on the frozen brief | Both references remained independently reachable. Zero supplier uploads or tasks. |

Every replay used a scripted LLM and a loopback supplier. External calls, charges, and real Final outputs were zero. The synthetic result demonstrates placement and self-check behavior. Final comparison aesthetics, supplier typography, and billing are pending.

The [After original and receipt](../1092-kigu-after-clean-scene-649c5773/live/) and [Before original and receipt](../1092-kigu-before-mild-wear-7e20216f/live/) are recorded separately. [Replay receipts](final-regression.json) pin the source, brief, route, expected copy, candidate tree and dist hashes. JUnit reports preserve exact browser outcomes.

The fixtures use the existing loopback guard and Chromium adapter in [the archived After replay](../1092-kigu-archived-after-replay-649c5773/support/native/). Set `KIGU_FINAL_HARNESS`, `KIGU_FINAL_CHECKOUT`, `KIGU_FINAL_PYTHON`, `KIGU_FINAL_AFTER` and `KIGU_FINAL_BEFORE` to the local path for each dependency. The originals need their accompanying evidence receipts. Invoke the selected original or corrected fixture with a fresh output directory, followed by `start frozen` or `cancel frozen`.
