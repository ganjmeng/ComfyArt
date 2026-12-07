# #1194 final exact targeted checks

Candidate `a2979881cf49c32eb4d013d54ebb72e529ef05cb`, tree `30e06d70f8770adc44aced4b9f9a6e36b92b60f8`, dist `c80170e091cd358d7ffd5949a7fd73448b6a99fe`. The 220 selected tests pass with the original application's test environment and loopback-only networking. This includes original-turn delivery, replay persistence and ownership, refund and stop handling, prior quote metadata, and the explicit language label pins.

Two additions check bound stopped history both with a cached quote and after a cold read without one. Both preserve the system's terminal interruption signal, with zero provider polls. The browser integrated rerun separately confirms the same source preserves the #46 recovery and live second-tab history.

[Exact JUnit](1194-a2979881-unit.xml) · [Output](1194-a2979881-unit.log)
