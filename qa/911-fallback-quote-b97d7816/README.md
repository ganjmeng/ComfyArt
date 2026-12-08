# #911 Shared fallback quote routing

Candidate `b97d7816ab6b1c234da1fa7f934a431b69aa0150` extends `4c54d1d301155846a9ff1e070225550604151365` and shares its `dist`. It remains an isolated candidate pending browser and provider handoff checks.

The parent control reproduced 11 failures. It priced the failed Seedream at 9 credits while preparing to run Flare at 17. The candidate uses the same fallback route at quote and MCP relay time. The Start card shows the fallback below the usual confirmation threshold. Cancel, expiry, unavailable prices and estimates produce no fallback call. A two-reference regression checks the chosen edit model and the quote's reference count.

The candidate passed 475 selected tests. The configuration skipped 2 Node-backed cases. Fixed test prices and loopback transport produced zero real supplier calls and zero spend.

Browser model substitution, provider price drift, and the effective inputs of direct and masked edits still require verification. External MCP priced confirmation and real output visual acceptance remain open.

[Machine-readable regression receipt](receipt.json)
