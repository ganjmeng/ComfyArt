import asyncio

from .._common import view_path
from ..bot_media import contact_sheet, jpeg, loop_change, loop_frames, video_frames

MAX_FRAMES = 16
SHEET_PX = 1536


async def _view_video(args: dict) -> dict:
    path = view_path(str(args.get("url") or ""))
    boundary = args.get("loop_boundary") is True
    if boundary:
        if any(key in args for key in ("start", "end", "frames")):
            raise ValueError("use loop_boundary alone with url")
        frames, duration = await asyncio.to_thread(loop_frames, path)
    else:
        count = max(2, min(int(args.get("frames") or 8), MAX_FRAMES))
        start = float(args.get("start") or 0)
        end = float(args["end"]) if args.get("end") is not None else None
        frames, duration = await asyncio.to_thread(video_frames, path, count, start, end)
    sheet = await asyncio.to_thread(lambda: jpeg(contact_sheet(frames, SHEET_PX, precise=True), SHEET_PX))
    result = {"duration_s": round(duration, 2),
              "frames_at_s": [round(at, 6) for at, _ in frames],
              "_images": [{"data": sheet["data"], "mime": sheet["media_type"]}]}
    if boundary:
        result["loop_cut_after"] = len(frames) // 2
        if region := await asyncio.to_thread(loop_change, frames):
            result["loop_change"] = region
    return result


TOOLS: dict[str, dict] = {
    "view_video": {
        "description": (
            "Look inside a video: sample at evenly spaced midpoints between start and end "
            "seconds (whole video by default). The sheet and frames_at_s report the displayed frames’ "
            "actual start times relative to the video. Times can repeat or precede start. url is "
            "the video URL from get_canvas or an attached video. frames 2-16 (default 8); narrow "
            "start/end to study one moment closely. For loops up to 900 frames use only url and "
            "loop_boundary=true for the last two then first two frames with actual timestamps. "
            "Clips under four frames show each frame once. loop_cut_after counts frames before the cut. "
            "Optional loop_change locates the 8x8 grid cell with the largest increase over both neighbors "
            "(left/top/right/bottom in full-resolution displayed pixels after quarter turns and mirrors, "
            "mean absolute luma changes 0-255 before/cut/after). "
            "Check the pixels: motion can also cause a change."),
        "inputSchema": {"type": "object", "properties": {
            "url": {"type": "string"}, "loop_boundary": {"type": "boolean"}, "frames": {"type": "integer"},
            "start": {"type": "number"}, "end": {"type": "number"}},
            "required": ["url"], "additionalProperties": False},
        "handler": _view_video,
    },
}
