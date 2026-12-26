import asyncio
import math

from .._common import view_path
from ..bot_media import animated_image, animation_poster, contact_sheet, jpeg, loop_change, loop_reversals, loop_review, transient_frames, video_frames

MAX_FRAMES = 16
SHEET_PX = 1536
_RECT = {
    "x": {"type": "integer", "minimum": 0}, "y": {"type": "integer", "minimum": 0},
    "width": {"type": "integer", "minimum": 1}, "height": {"type": "integer", "minimum": 1},
}


def _review_motion(path, *, transient=False, boundary=False, scan_box=None, **sampling):
    cycle = animated_image(path, transient=transient, boundary=boundary, scan_box=scan_box, **sampling)
    if cycle is not None:
        return cycle
    # animated_image validates the color before dispatching by file signature.
    matte = sampling.pop("matte").lower() if "matte" in sampling else None
    metadata = {}
    if transient:
        return (*transient_frames(path, scan_box=scan_box, matte=matte, metadata=metadata), metadata)
    if boundary:
        frames, duration, timing = loop_review(path, matte=matte, metadata=metadata)
        metadata.update(timing)
    else:
        frames, duration = video_frames(path, matte=matte, metadata=metadata, **sampling)
    return frames, duration, None, metadata


def _review_poster(path, box, **options):
    image, metadata = animation_poster(path, **options)
    result = {**metadata, "poster_only": True, "source_px": list(image.size)}
    if box:
        if box[2] > image.width or box[3] > image.height:
            raise ValueError("crop must fit the displayed poster")
        image = image.crop(box)
        result["crop_px"] = box
    preview = jpeg(image, SHEET_PX, preserve_chroma=True)
    result["_images"] = [{"data": preview["data"], "mime": preview["media_type"]}]
    return result


async def _view_video(args: dict) -> dict:
    path = view_path(str(args.get("url") or ""))
    box = None
    if "crop" in args:
        rect = args["crop"]
        if (not isinstance(rect, dict) or rect.keys() != _RECT.keys()
                or any(type(v) is not int or v < _RECT[k]["minimum"] for k, v in rect.items())):
            raise ValueError("crop requires nonnegative integer x/y and positive integer width/height")
        x, y = rect["x"], rect["y"]
        box = [x, y, x + rect["width"], y + rect["height"]]
    poster = args.get("poster_only", False)
    if not isinstance(poster, bool):
        raise ValueError("poster_only must be a boolean")
    if poster:
        if args.keys() - {"url", "poster_only", "matte", "crop"}:
            raise ValueError("use poster_only only with url and optional crop and matte")
        options = {"matte": args["matte"]} if "matte" in args else {}
        return await asyncio.to_thread(_review_poster, path, box, **options)
    scan = args.get("scan_crop", False)
    boundary = args.get("loop_boundary") is True
    if not isinstance(scan, bool) or (scan and (not box or not (boundary or args.get("transient") is True))):
        raise ValueError("scan_crop requires transient=true or loop_boundary=true and a crop")
    if scan and min(box[2] - box[0], box[3] - box[1]) < 8:
        raise ValueError("scan_crop requires a crop of at least 8x8")
    if args.get("transient") is True:
        if boundary or any(key in args for key in ("start", "end", "frames", "at_s")):
            raise ValueError("use transient only with url and optional crop, scan_crop and matte")
        sampling = {"transient": True, "scan_box": box if scan else None}
    elif "at_s" in args:
        times = args["at_s"]
        if boundary or any(key in args for key in ("start", "end", "frames")):
            raise ValueError("use at_s without start, end, frames or loop_boundary")
        if (not isinstance(times, list) or not 1 <= len(times) <= MAX_FRAMES
                or any(type(t) not in (int, float) or not 0 <= t < math.inf for t in times)
                or any(a >= b for a, b in zip(times, times[1:]))):
            raise ValueError("at_s requires 1-16 strictly increasing finite nonnegative seconds")
        sampling = {"count": len(times), "at_s": times}
    elif boundary:
        if any(key in args for key in ("start", "end", "frames")):
            raise ValueError("use loop_boundary without start, end or frames")
        sampling = {"boundary": True}
    else:
        count = max(2, min(int(args.get("frames") or 8), MAX_FRAMES))
        start, end = args.get("start", 0), args.get("end")
        if any(type(args[k]) not in (int, float) or not 0 <= args[k] < math.inf
               for k in ("start", "end") if k in args):
            raise ValueError("start and end must be finite nonnegative seconds")
        if end is not None and end <= start:
            raise ValueError("end must be later than start")
        sampling = {"count": count, "start": start, "end": end}
    if "matte" in args:
        sampling["matte"] = args["matte"]
    frames, duration, candidate, metadata = await asyncio.to_thread(_review_motion, path, **sampling)
    sizes = {image.size for _, image in frames}
    if box and (len(sizes) != 1 or box[2] > frames[0][1].width or box[3] > frames[0][1].height):
        raise ValueError("crop must fit every sampled frame of a fixed display size")
    sheet = await asyncio.to_thread(
        lambda: jpeg(contact_sheet(frames, SHEET_PX, precise=True, crop_box=box),
                     SHEET_PX, preserve_chroma=True)
    )
    result = {**metadata, "duration_s": round(duration, 3 if "cycle_frames" in metadata else 2),
              "frames_at_s": [round(at, 6) for at, _ in frames],
              "_images": [{"data": sheet["data"], "mime": sheet["media_type"]}]}
    # The six-decimal display time can precede the frame (e.g. 1/30 s).
    # Seek just inside it instead. A single float step avoids rounding a
    # rational PTS down again when at_s is serialized and parsed as decimal.
    starts = [at for at, _ in frames]
    if "at_s" not in args and min(starts) >= 0:
        result["recheck_at_s"] = [math.nextafter(at, math.inf) if at else 0.0 for at in starts]
    if sampling.get("end") is not None and sampling["end"] > duration:
        result["clipped_range_s"] = [sampling["start"], duration]
    if candidate:
        result["transient"] = candidate
    if "at_s" in args:
        result["requested_at_s"] = args["at_s"]
    if len(sizes) == 1:
        result["source_px"] = list(frames[0][1].size)
    if box:
        result["crop_px"] = box
    if boundary:
        result["loop_cut_after"] = len(frames) // 2
        area = box if scan else None
        if area:
            result["loop_scan_px"] = area
        if region := await asyncio.to_thread(loop_change, frames, scan_box=area):
            result["loop_change"] = region
        if color := await asyncio.to_thread(loop_change, frames, chroma=True, scan_box=area):
            result["loop_color_change"] = color
        result.update(await asyncio.to_thread(loop_reversals, frames, scan_box=area))
    return result


TOOLS: dict[str, dict] = {
    "view_video": {
        "description": (
            "Look inside a video or one animated WebP, GIF or APNG cycle (2-900 frames, up to 64 MiB, "
            "8,847,360 pixels/frame, separate poster excluded). "
            "has_fallback_poster=true means an APNG includes a separate static image. "
            "Pass poster_only=true with url and optional crop and matte to inspect it without timestamps. "
            "For animated images and video decoded with alpha, matte sets a #RRGGBB background for preview "
            "and visual checks (default #e5e5e5). preview_matte reports the color. The file is unchanged. "
            "For tagged animations preview_icc reports converted_to_srgb before compositing or unapplied. "
            "If unapplied, verify colors separately. "
            "For video, audio_streams counts embedded audio tracks, including silent ones. Audio is not decoded. "
            "duration_s follows the video track. With audio, container_duration_s can include a longer "
            "soundtrack or start offset. duration_estimated=true marks a fallback to container timing. "
            "For animated images duration_s covers one cycle. play_count includes the first play "
            "(0 repeats forever, 1 stops at the end, players may override). "
            "Sample at evenly spaced midpoints between start and end "
            "seconds (whole video by default). Require 0 <= start < end and start before media end. "
            "If end exceeds playback, clipped_range_s gives the available [start, end] in seconds. "
            "The sheet and frames_at_s report the displayed frames’ "
            "rounded start times relative to the video. Times can repeat or precede start. "
            "For a crop of the same frame, reuse requested_at_s or copy its recheck_at_s entry exactly. "
            "Entries follow sheet order. Sort and deduplicate before passing several to at_s. url is "
            "the media URL from get_canvas or an attachment. frames 2-16 (default 8); narrow "
            "start/end to study one moment closely. Alternatively pass at_s for "
            "1-16 increasing playback times in seconds before the end. requested_at_s echoes "
            "those instants so you can match samples across clips. For loops up to 900 frames use "
            "loop_boundary=true for the last two then first two frames with actual timestamps. "
            "Clips under four frames show each frame once. loop_cut_after counts frames before the cut. "
            "When timestamps increase, longest_hold reports duration_ms, median_ms, number of intervals "
            "and the first longest interval's midpoint at_s for reinspection. Video uses adjacent timestamps "
            "only (includes_last=false). Animated images include the final delay. "
            "For repeated animations with identical first and last frames on the preview matte, "
            "seam_hold_min_ms sums their holds before cropping. Other matching frames may extend the pause. "
            "For animated images compare seam_timing_ms first and last frame holds with the full-cycle "
            "median to check for pauses. A one-play file has no automatic cut back to the start. "
            "Optional loop_change locates the 8x8 grid cell with the largest increase over both neighbors "
            "(left/top/right/bottom in full-resolution displayed pixels after quarter turns and mirrors, "
            "mean absolute luma changes 0-255 before/cut/after). "
            "Optional loop_color_change independently locates the largest such jump in Cb or Cr "
            "(same fields, channel names the measured chroma band). Inspect this box even if luma is steady. "
            "Optional seam_reversal flags the strongest one-frame RGB reversal across a hypothetical loop "
            "(frame first or last, score 1-255 at 128x128, full-frame box_px). Check the original detail. "
            "Optional seam_held_reversal (score, box_px) finds local RGB changes held across both last and "
            "first frames that return to the prior color on frame two. Check intent and motion before judging. "
            "For suspected single-frame flicker use transient=true with url and optional crop, scan_crop and matte "
            "(3-900 frames). Scan all interior frames for a local change that immediately reverses. "
            "Returns before/candidate/after, frames_scanned, strongest 8x8 grid box_px on the full frame "
            "and RGB reversal score (0-255). Zero means no signal at 128x128, box_px null. Motion can score high. "
            "Optional transient.peak_step identifies the first largest adjacent change, even if it persists. "
            "Compare rgb_mae (0-255) to nearest-rank p95 across adjacent 128x128 previews within one play, "
            "excluding negative start times. Recheck with its at_s pair. A cut or intended motion can also peak. "
            "For uneven motion, pass transient.strongest_steps.at_s back to review the frames just after "
            "the 2-8 largest nonzero changes in time order. Matching rgb_mae values measure change, not speed. "
            "Optional transient.held_reversal ranks reversals held for at least two frames in one grid cell "
            "even if other cells move. Only that cell must stay identical in the scan previews. "
            "It gives local frames, duration_ms, score and full-frame "
            "box_px. Pass its at_s list back to inspect before, during and after, even if the single-frame "
            "score is zero. The returned sheet is still the single-frame candidate. "
            "Optional transient.repeated_preview gives the longest consecutive run of identical 128x128 "
            "scan previews (frames >= 2, first tie wins). first_s and last_s are frame starts in seconds. "
            "repeated_preview_by_time ranks those runs by measured duration_ms instead of frame count. "
            "initial_preview and final_preview measure the opening and ending runs within one play, even one frame. "
            "For repeating animated images, seam_preview_ms joins matching end and start previews "
            "only if the scan changed during the cycle. It measures the selected scan, not full-frame equality. "
            "lower_bound=true excludes the last frame's unknown hold. Video includes it only when the final "
            "frame duration agrees with the video track end. at_s gives a midpoint when the interval is positive. "
            "Check the originals for subtle motion or compression differences. "
            "By default crop only changes the preview. With transient=true and a crop of at least 8x8, "
            "set scan_crop=true to rank changes inside that region only. transient.scan_px confirms the "
            "region. box_px still uses full display coordinates. "
            "For any mode, inspect the whole frame first. source_px gives its displayed width and height "
            "when constant. Optional crop selects the same detail before resizing, in those pixels from "
            "the top left. crop_px gives left/top/right/bottom, right and bottom exclusive. "
            "Sheet columns adapt to frame or crop proportions. Read left to right, then top to bottom. "
            "Loop changes and reversals use full frames unless loop_boundary=true with a crop of at least 8x8 "
            "and scan_crop=true. Then loop_scan_px confirms the scan, box_px stays in display coordinates "
            "and seam_hold_min_ms still compares whole frames. "
            "Check the pixels: motion can also cause a change."),
        "inputSchema": {"type": "object", "properties": {
            "url": {"type": "string"}, "loop_boundary": {"type": "boolean"}, "frames": {"type": "integer"},
            "matte": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            "poster_only": {"type": "boolean"},
            "transient": {"type": "boolean"}, "scan_crop": {"type": "boolean"},
            "crop": {"type": "object", "properties": _RECT, "required": list(_RECT), "additionalProperties": False},
            "at_s": {"type": "array", "items": {"type": "number", "minimum": 0},
                     "minItems": 1, "maxItems": MAX_FRAMES},
            "start": {"type": "number", "minimum": 0}, "end": {"type": "number", "exclusiveMinimum": 0}},
            "required": ["url"], "additionalProperties": False},
        "handler": _view_video,
    },
}
