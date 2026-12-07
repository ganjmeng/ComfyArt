# #1184 bilingual Claude Code guard replay

Exact `abaf51b3d5249b2e5c5f28650cbf7c10a2a41015` passed all ten ordinary replays in Chinese and all ten in English under four `pytest-xdist` workers with `loadfile` scheduling. The other three worker slots exercised 560 passing adjacent MCP admission, external provider, and quote retry cases across those batches. The test processes used the real HTTP dispatcher with simulated Claude Code and browser submissions. All networking was limited to loopback and no provider credentials were loaded. [Ordinary and controlled case comparison](comparison.json)

| Controlled dispatch | Chinese | English | Mock submissions per case |
| --- | --- | --- | --- |
| Main `9db92755` | Fifth submit accepted | Fifth submit accepted | 5 |
| Exact `abaf51b3` | Late dispatch refused | Late dispatch refused | 4 |

The controlled diagnostic held a request already received after the Stop flag was set. It allowed the original turn to retire with four submissions, then released that same request to the real dispatcher with its former guard absent. Main issued an extra mock holder. The candidate returned a tool error and issued no extra holder. The test fixture and dispatcher under test were left intact while the diagnostic controlled the completion order. [Main JSONL](controlled-baseline.jsonl) · [Candidate JSONL](controlled-exact.jsonl) · [Main JUnit](controlled-baseline.xml) · [Candidate JUnit](controlled-exact.xml)

Both checkouts were clean before and after the runs. Each batch used its own temporary home and folder. All 12 temporary folders were removed. The retained logs and JUnit contain simulated diagnostics, and the artifact scan found no recognizable credential formats. [Source and dist pins](pins.txt) · [Harness checksums](harness-sha256.txt) · [Exit codes](exit-status.txt)

Run the same ten batches and controlled pair with the two clean checkouts listed in `pins.txt`. Use Linux, a C compiler, and a Python environment with the project's runtime and test dependencies, including `pytest-xdist`. The portable runner compiles the included loopback guard into a temporary directory. Set `REPLAY_PYTHON` to select the test environment and `CC` to select the compiler. The original execution used the same sources and test arguments with the existing workspace build of the loopback guard.

```bash
REPLAY_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /path/to/exact/ComfyArt /path/to/main/ComfyArt \
  /tmp/1184-replay-next 10
```
