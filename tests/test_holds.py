"""Within-shot timing matters even when every input averages the same fps."""
import shutil
import subprocess
from array import array
from fractions import Fraction

import pytest

av = pytest.importorskip("av")
from ComfyArt.api import wavespeed as ws

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def _shot(path, ticks, audio=False):
    # The unselected pictures become holds. Keep the final tick to give it 100 ms.
    select = "+".join(f"eq(n,{t})" for t in ticks)
    # Noise before the cut must disappear. A second burst marks 250 ms after the cut.
    signal = "anoisesrc=r=48000:d=1:seed=125,volume=0:enable='between(t,0.3,0.6)+gt(t,0.8)'"
    track = ["-f", "lavfi", "-i", signal, "-c:a", "aac"] if audio else []
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=96x64:rate=10:duration=1", *track,
                    "-vf", f"select='{select}'", "-fps_mode", "passthrough",
                    "-threads", "1", "-bf", "0", str(path)], check=True)
    assert _clock(path)[0] == ticks
    return str(path)


def _clock(path):
    with av.open(str(path)) as box:
        video = box.streams.video[0]
        pts = [10 * f.pts * f.time_base for f in box.decode(video=0)]
        return pts, 10 * video.duration * video.time_base


@pytest.mark.parametrize("muted", [False, True])
def test_preserve_intra_shot_holds(tmp_path, muted):
    first = _shot(tmp_path / "a.mp4", [0, 1, 2, 7, 9])
    second = _shot(tmp_path / "b.mp4", [0, 4, 5, 8, 9], audio=True)
    out = str(tmp_path / "cut.mp4")
    ws._concat([first, second], out, muted=muted)
    pts, length = _clock(out)
    # Second scene's duplicate lasts four ticks. Dropping its mean length is wrong.
    assert pts == [0, 1, 2, 7, 9, 10, 11, 14, 15]
    assert length == 16
    with av.open(out) as box:
        assert bool(box.streams.audio) == (not muted)
        if not muted:
            track = box.streams.audio[0]
            assert abs(track.duration * track.time_base - Fraction(8, 5)) <= Fraction(1, 1000)

    if not muted:
        pcm = array("h", subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i", out,
                    "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]))
        assert max(map(abs, pcm[:9000])) < 100
        assert max(map(abs, pcm[9900:10800])) > 1000


def test_hold_in_single_scene(tmp_path):
    ticks = [0, 2, 3, 4, 9]
    source = _shot(tmp_path / "input.mp4", ticks)
    path = str(tmp_path / "vfr.mp4")
    # Give the final frame an explicit 300 ms exposure, independent of the preceding spacing.
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", source, "-c", "copy",
                    "-bsf:v", "setts=duration=0.3/TB", path], check=True)
    assert _clock(path) == (ticks, 12)
    out = str(tmp_path / "out.mp4")
    ws._concat([path], out)
    assert _clock(out) == (ticks, 12)
