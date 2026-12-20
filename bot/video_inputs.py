"""Validate generate_video modes before any model choice can discard an input."""

REFERENCE_LIMITS = {"reference_images": 9, "reference_videos": 3, "reference_audios": 3}
SINGLE_INPUTS = ("first_frame", "last_frame", "motion_video", "speech_audio")


def _invalid(message: str) -> dict:
    return {"kind": "invalidVideoInputs", "status": "failed", "error": message,
            "submitted": False, "charged": False, "generation_succeeded": False, "fallback_blocked": True}


def video_input_error(args: dict) -> dict | None:
    """Return an actionable refusal. Never pick between the user's references or swap frame roles."""
    for key in SINGLE_INPUTS:
        if key in args and (not isinstance(args[key], str) or not args[key].strip()):
            return _invalid(f"{key} 需要有效的素材 ID。 / Provide a nonempty media ID for {key}.")

    for key, limit in REFERENCE_LIMITS.items():
        refs = args.get(key, [])
        if (not isinstance(refs, list) or len(refs) > limit
                or any(not isinstance(ref, str) or not ref.strip() for ref in refs)):
            return _invalid(f"{key} 需要素材 ID 列表，最多 {limit} 项。 / Use an array of up to {limit} media IDs for {key}.")

    if any(args.get(k) for k in REFERENCE_LIMITS) and any(args.get(k) for k in SINGLE_INPUTS):
        return _invalid("参考素材不能与首尾帧、动作或口型驱动混用。请确认要保留哪种方式。 / "
                        "References cannot be combined with frames, motion or lip sync. Ask which mode to keep.")
    if args.get("motion_video") or args.get("speech_audio"):
        if (args.get("motion_video") and args.get("speech_audio")) or not args.get("first_frame") or args.get("last_frame"):
            return _invalid("动作或口型驱动需要首帧，只能选一种驱动，不能指定尾帧。 / "
                            "Use first_frame with either motion_video or speech_audio, without last_frame.")
    if args.get("last_frame") and not args.get("first_frame"):
        return _invalid("指定尾帧还需要首帧。请确认起始画面。 / last_frame requires first_frame. Confirm the starting image.")
    return None
