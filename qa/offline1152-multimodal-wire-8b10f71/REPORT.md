# Multimodal video references at the WaveSpeed boundary

Candidate `8b10f71ac00e29bdb279eee9b97cc34b82474b05` on baseline `7a515e91c9121932f5db3be424acb78361e74b7d`.

`test_reference_motion_lipsync` sends a synthetic PNG, a one-frame MPEG-4 clip and a PCM WAV through the real adapter to a loopback HTTP server. The test follows every reference in the three model POSTs back to the bytes received by the multipart upload endpoint. WaveSpeed supplies no output media in this test. All data is synthetic and provider spend was zero.

| Replay | Reference-to-video `image / video / audio` bytes | Uploads | Accepted model POSTs | Test outcome |
| --- | --- | ---: | ---: | --- |
| [Baseline with exchanged video and audio roles](baseline-swap.json) | PNG / WAV / MP4 | 3 | 3 | [Passed](baseline-swap.log) |
| [Candidate with correct roles](candidate-correct.json) | PNG / MP4 / WAV | 3 | 3 | [Passed](candidate-correct.log) |
| [Candidate with exchanged video and audio roles](candidate-swap.json) | PNG / WAV / MP4 | 3 | 3 | [Failed at the video identity assertion](candidate-swap.log) |

Each row includes one MiniMax H3 reference-to-video request, one Wan motion-control request and one InfiniteTalk lip-sync request. The mutation swaps two values before the production adapter's normal upload and HTTP submission. The JSON records actual mock model requests and the hashes of the multipart upload bodies. The names in the mock's returned URLs end in `.png` for every file; hashes are joined to the actual body rather than inferring the type from that URL. [Synthetic image](synthetic.png) · [Synthetic clip](synthetic.mp4) · [Synthetic recording](synthetic.wav)

From the corresponding checkout run `GATE=1 PYTHONDONTWRITEBYTECODE=1 python /path/to/replay.py CASE` with `CASE` set to `baseline-swap`, `candidate-correct` or `candidate-swap`. The last replay should return status 1. The `replay.py` harness blocks non-loopback sockets.

The normal adapter, quote comparison and transcription suite passed 182 tests. [Suite log](suite.log)

```bash
GATE=1 COMFYART_SKIP_NODE_TESTS=1 python -m pytest -q tests/test_wavespeed.py tests/test_quote_equals_charge_203.py tests/test_transcribe_caption_quote.py
```
