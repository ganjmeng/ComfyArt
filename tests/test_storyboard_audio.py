"""Real MP4 assembly, local scene responses. No model or network needed."""
from array import array
import shutil
import subprocess

import av
import pytest

from ComfyArt.api import wavespeed as ws


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
async def test_storyboard_audio_timeline(tmp_path, monkeypatch):
    monkeypatch.setattr(ws.folder_paths, "get_output_directory", lambda: str(tmp_path))
    monkeypatch.setattr(ws.folder_paths, "get_input_directory", lambda: str(tmp_path / "input"))
    monkeypatch.setattr(ws, "_jobs", {})
    monkeypatch.setattr(ws, "resolve_model", lambda feature, model: "local")
    directory = tmp_path / ws.SUBFOLDER
    directory.mkdir()
    # Six frames each. A short tone, a silent clip, then a long tone with a
    # one-frame quiet lead-in that must be dropped with the repeated frame.
    for i, tone in enumerate(("sine=f=400:r=32000:d=0.3", None, "sine=f=900:r=44100:d=1")):
        sound = ["-f", "lavfi", "-i", tone, "-c:a", "aac"] if tone else []
        if i == 2:
            sound += ["-af", "adelay=100:all=1"]
        offset = ["-output_ts_offset", "1.5"] if i == 2 else []
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"color={('blue', 'black', 'green')[i]}:s=160x90:r=10:d=0.6",
                        *sound, *offset, "-threads", "1", str(directory / f"{i}.mp4")], check=True)

    async def quote(model, inputs):
        return 0, "quote"

    async def submit(job, *, storyboard=None):
        assert job["params"] == params
        return job["prompt"]

    async def poll(task):
        ref = dict(filename=f"{task}.mp4", subfolder=ws.SUBFOLDER, type="output")
        return ws._history(task, "completed", [], {"ws": {"images": [ref]}})

    monkeypatch.setattr(ws, "quote", quote)
    monkeypatch.setattr(ws, "submit", submit)
    monkeypatch.setattr(ws, "poll", poll)
    for intent, order in [(True, "012"), (False, "02"), (None, "2"), (True, "11")]:
        params = {} if intent is None else {"generate_audio": intent}
        group = await ws._submit_scenes({"params": params, "scenes": [{"prompt": i} for i in order]})
        for _ in order:
            result = (await ws._poll_group(group, ws._jobs[group]))["ws:" + group]
        assert result["generation_succeeded"]
        path = ws._ref_path(result["outputs"]["ws"]["images"][0])
        with av.open(path) as joined:
            frames = 1 + 5 * len(order)
            assert sum(1 for _ in joined.decode(video=0)) == frames
            assert len(joined.streams.audio) == int(intent is not False and order != "11")
            if not joined.streams.audio:
                continue
            audio = joined.streams.audio[0]
            assert abs(float(audio.duration * audio.time_base) - frames / 10) < 0.025
        if order == "012":
            pcm = array("h", subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i", path,
                                                     "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]))
            assert max(pcm[800:1600]) > 500
            assert max(map(abs, pcm[3200:8640])) < 50
            assert max(pcm[8960:9360]) > 500


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_storyboard_mixed_rates_and_dropped_audio(tmp_path):
    paths = []
    for i, (rate, duration) in enumerate([(12, "0.5"), (20, "0.05"), (20, "0.5")]):
        paths.append(str(tmp_path / f"{i}.mp4"))
        sound = ["-f", "lavfi", "-i", "sine=f=600:d=0.8"] if i else []
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"color=red:s=96x64:r={rate}:d={duration}", *sound, "-threads", "1", paths[-1]], check=True)
    path = str(tmp_path / "all.mp4")
    ws._concat(paths[:2], path)
    with av.open(path) as joined:
        assert not joined.streams.audio
        assert sum(1 for _ in joined.decode(video=0)) == 6
    ws._concat(paths, path)
    with av.open(path) as joined:
        times = [f.time for f in joined.decode(video=0)]
        assert times == pytest.approx([i / 12 for i in range(6)] + [0.5 + i / 20 for i in range(9)], abs=0.001)
        assert len(joined.streams.audio) == 1
        for stream in joined.streams:
            assert float(stream.duration * stream.time_base) == pytest.approx(0.95, abs=0.002)
    pcm = array("h", subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i", path,
                                             "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]))
    assert max(map(abs, pcm[:3600])) < 50
    assert max(pcm[4160:4560]) > 500


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
@pytest.mark.parametrize("default", ["tone", "silence", "ambiguous"])
def test_playback_audio_for_storyboard_and_timeline(tmp_path, default):
    from ComfyArt.api.audio_evidence import decoded_audio
    from ComfyArt.timeline import render

    # Audio before video makes the first track's absolute stream index zero.
    src = str(tmp_path / "tracks.mp4")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=64x48:r=10:d=0.5",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:d=0.5", "-f", "lavfi", "-i", "sine=d=0.5",
                    "-map", "1:a", "-map", "0:v", "-map", "2:a", "-c:a", "aac", "-threads", "1",
                    "-disposition:a:0", "0" if default == "tone" else "default",
                    "-disposition:a:1", "0" if default == "silence" else "default", src], check=True)
    spec = dict(width=64, height=48, fps=10, video=[dict(src=src, start=0, duration=0.5)])
    for name in ("storyboard", "timeline"):
        path = str(tmp_path / f"{name}.mp4")

        def export(muted=False):
            if name == "storyboard":
                ws._concat([src], path, muted=muted)
            else:
                spec["video"][0]["muted"] = muted
                render(spec, path, resolve=lambda p: p)

        if default == "ambiguous":
            with pytest.raises(ValueError, match="unique default"):
                export()
            export(muted=True)
        else:
            export()
        with av.open(path) as movie:
            assert decoded_audio(movie)["decoded_audio"] == {
                "tone": ["nonzero"], "silence": ["zero"], "ambiguous": [],
            }[default], name
