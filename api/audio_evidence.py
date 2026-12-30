"""Bounded per-track evidence for visual review and explicit silent deliveries."""
from fractions import Fraction


def decoded_audio(container):
    """Consume this open container, without assuming any signal is audible."""
    import numpy as np

    tracks = list(container.streams.audio)
    if not container.streams.video or len(tracks) > 4:
        raise ValueError("audio_only requires a video with up to four audio tracks")
    if not tracks:
        return {"audio_streams": 0, "decoded_audio": []}
    lengths = {track.index: Fraction() for track in tracks}
    signal = set()
    budget = 24_000_000
    for index, packet in enumerate(container.demux(*tracks)):
        if index >= 30_000 or packet.is_corrupt:
            raise ValueError("audio_only packet limit reached or damaged packet")
        for frame in packet.decode():
            budget -= frame.samples * len(frame.layout.channels)
            if budget < 0 or frame.is_corrupt or frame.sample_rate <= 0:
                raise ValueError("audio_only sample limit reached or damaged frame")
            data = frame.to_ndarray()
            if not np.isfinite(data).all():
                raise ValueError("audio_only cannot verify non-finite samples")
            if np.any(data != (128 if data.dtype == np.uint8 else 0)):
                signal.add(packet.stream.index)
            lengths[packet.stream.index] += Fraction(frame.samples, frame.sample_rate)

    levels = []
    for track in tracks:
        decoded = lengths[track.index]
        expected = track.duration * track.time_base if track.duration and track.time_base else 0
        if not decoded or decoded < expected:
            levels.append("unverified")
        else:
            levels.append("nonzero" if track.index in signal else "zero")
    return {"audio_streams": len(tracks), "decoded_audio": levels}
