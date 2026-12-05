"""#707: linkedin-banner is 1584×396. Passing width and height is not enough when the
model schema snaps them to an aspect ratio.

A model can take that canvas only when the adapter would submit size ``W*H`` and
would not also send a snapped aspect_ratio. That is read from the catalog schema.
``wavespeed-ai/qwen-image-2.0/text-to-image`` is preferred only when its schema
says so; it is not treated as capable if the field is missing. An aspect enum
that merely contains ``4:1`` is not an exact pixel size.

No WaveSpeed call lives here.
"""
from __future__ import annotations

import re
from fractions import Fraction

from .wavespeed import _nearest, _resolution, _schema, _size_value, submits_size_field

SKILL = "linkedin-banner"
# Skills whose auto path must submit exact pixels. Others stay on the normal table.
EXACT_SKILLS = frozenset({SKILL, "before-after", "pose-fission", "game-art"})
# Used only after accepts_exact_pixels is true and the id is on the curated feature list.
VERIFIED = {
    "text_to_image": "wavespeed-ai/qwen-image-2.0/text-to-image",
    "image_edit": "wavespeed-ai/qwen-image-2.0/edit",
}

# A later pass (the canvas relay) no longer has the user's message. The chat
# pass records the pixels they asked for here so both passes pin the same way.
USER_PIXELS_KEY = "_user_pixels"
# 3–5 digits so a ratio like 16:9 or a small grid like 3x3 is not a pixel size.
_PIXEL_PAIR = re.compile(r"(?<!\d)(\d{3,5})\s*[x×*]\s*(\d{3,5})(?!\d)", re.IGNORECASE)
_PIXEL_WH = re.compile(
    r"(?i)(?:\bwidth\b|宽)\s*[=:：]?\s*(\d{3,5}).{0,40}?(?:\bheight\b|高)\s*[=:：]?\s*(\d{3,5})"
)


def _pixel_pair(text: str) -> tuple[int, int] | None:
    m = _PIXEL_PAIR.search(text) or _PIXEL_WH.search(text)
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    if w < 64 or h < 64:
        return None
    return w, h


def explicit_user_pixels(user_text: str | None, args: dict | None = None) -> tuple[int, int] | None:
    """Pixels the user asked for. A skill table, or a size copied into the image prompt, is not one.

    Only the user's own message counts, plus the ``_user_pixels`` marker a previous
    pass stored so the relay agrees. ``2048x1152`` inside the prompt does not.
    App-injected turn text (the skill start line and Output lock, which may list
    ``1:1 = 2048x2048``) is stripped first: those are skill-table sizes, not a
    user request.
    """
    args = args or {}
    text = str(user_text or "")
    try:
        from ..bot.skill_output import own_user_text
        text = own_user_text(text)
    except Exception:
        pass
    for blob in (str(args.get(USER_PIXELS_KEY) or ""), text):
        found = _pixel_pair(blob)
        if found:
            return found
    return None


def running_feature(args: dict) -> str:
    if args.get("refs") or args.get("base"):
        return "image_edit"
    return "text_to_image"


def pixels_of(args: dict) -> tuple[int, int] | None:
    try:
        w, h = int(args.get("width")), int(args.get("height"))
    except (TypeError, ValueError):
        return None
    if w < 1 or h < 1:
        return None
    return w, h


def provider_submit(schema: dict, w: int, h: int, model: str = "") -> dict:
    """The size fields build_payload would send. No HTTP."""
    props = (schema or {}).get("properties") or {}
    out: dict = {}
    if "size" in props and submits_size_field(props.get("size") or {}, model):
        out["size"] = _size_value(props["size"], int(w), int(h))
    enum = (props.get("aspect_ratio") or {}).get("enum")
    if enum:
        out["aspect_ratio"] = _nearest(list(enum), int(w) / int(h))
    res = (props.get("resolution") or {}).get("enum")
    if res:
        out["resolution"] = _resolution(list(res), max(int(w), int(h)))
    return out


def schema_is_tier_only(schema: dict | None) -> bool:
    """True when the model takes a resolution tier and has no width, height, or size field.

    Decided only from the schema properties. No model id is read.
    """
    props = (schema or {}).get("properties") or {}
    has_tier = bool((props.get("resolution") or {}).get("enum"))
    has_pixels = any(key in props for key in ("width", "height", "size"))
    return has_tier and not has_pixels


class CoverCropError(Exception):
    """The provider file cannot be fitted to the output lock without upscaling or over-cropping."""

    def __init__(self, message: str, *, read_error: bool = False):
        super().__init__(message)
        self.read_error = read_error


def cover_crop_to_lock(data: bytes, lock_w: int, lock_h: int, *, save_format: str = "PNG") -> tuple[bytes, dict]:
    """Lanczos-scale so the image just covers the lock, then center-crop.

    No upscale, no non-proportional stretch, no pad, and no drawn content.
    The returned bytes are the locked canvas. ``info`` keeps the raw provider
    size and the final size.
    """
    import io
    import math

    from PIL import Image

    lock_w, lock_h = int(lock_w), int(lock_h)
    if lock_w < 1 or lock_h < 1:
        raise CoverCropError(
            "没有通过：锁定宽高无效，没有裁切。"
            " / Not accepted: the output lock has no pixel size, so nothing was cropped."
        )
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            raw_w, raw_h = img.size
            if raw_w < 1 or raw_h < 1:
                raise CoverCropError(
                    "没有通过：原图没有可读像素，没有裁切。"
                    " / Not accepted: the provider file has no readable pixels, so nothing was cropped."
                )
            if raw_w < lock_w or raw_h < lock_h:
                raise CoverCropError(
                    f"没有通过：没有放大，原图 {raw_w}×{raw_h} 小于锁定 {lock_w}×{lock_h}。"
                    f" / Not accepted: Not upscaled, the provider file is {raw_w}×{raw_h} and the lock is {lock_w}×{lock_h}."
                )
            if ratio_error((lock_w, lock_h), (raw_w, raw_h)) > RATIO_TOLERANCE:
                raise CoverCropError(
                    f"没有通过：比例误差超过 1%，原图 {raw_w}×{raw_h}，锁定 {lock_w}×{lock_h}。"
                    f" / Not accepted: ratio error exceeds 1%, provider {raw_w}×{raw_h}, lock {lock_w}×{lock_h}."
                )
            scale = max(lock_w / raw_w, lock_h / raw_h)
            scaled_w = max(lock_w, math.ceil(raw_w * scale - 1e-9))
            scaled_h = max(lock_h, math.ceil(raw_h * scale - 1e-9))
            crop_w, crop_h = scaled_w - lock_w, scaled_h - lock_h
            if (scaled_w, scaled_h) != (raw_w, raw_h):
                img = img.resize((scaled_w, scaled_h), Image.Resampling.LANCZOS)
            left = (scaled_w - lock_w) // 2
            top = (scaled_h - lock_h) // 2
            img = img.crop((left, top, left + lock_w, top + lock_h))
            if img.size != (lock_w, lock_h):
                raise CoverCropError(
                    f"没有通过：裁切结果不是锁定尺寸 {lock_w}×{lock_h}。"
                    f" / Not accepted: the crop did not land on {lock_w}×{lock_h}."
                )
            buf = io.BytesIO()
            fmt = (save_format or "PNG").upper()
            if fmt == "JPG":
                fmt = "JPEG"
            if fmt not in ("PNG", "JPEG", "WEBP"):
                fmt = "PNG"
            if fmt == "JPEG" and img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(buf, format=fmt)
    except CoverCropError:
        raise
    except Exception as exc:  # noqa: BLE001 - unreadable bytes are a failed fit, not a delivery
        raise CoverCropError(
            "没有通过：原图读不出像素，没有裁切。"
            " / Not accepted: the provider file could not be read, so nothing was cropped.",
            read_error=True,
        ) from exc
    info = {
        "raw": {"width": int(raw_w), "height": int(raw_h)},
        "scaled": {"width": int(scaled_w), "height": int(scaled_h)},
        "final": {"width": lock_w, "height": lock_h},
        "crop_px": {"width": int(crop_w), "height": int(crop_h)},
    }
    return buf.getvalue(), info


def accepts_exact_pixels(schema: dict, w: int, h: int, model: str = "") -> bool:
    """True only when the submit is the exact ``W*H`` string and no snapped ratio."""
    sent = provider_submit(schema, w, h, model)
    return sent.get("size") == f"{int(w)}*{int(h)}" and "aspect_ratio" not in sent


def reconcile(requested: tuple[int, int], provider_pixels: tuple[int, int] | None) -> dict:
    """Compare a locked canvas with pixels read from the provider file.

    ``provider_pixels`` is None when the file could not be decoded. Delivery is
    those file pixels only when they match; this does not resize anything.
    """
    req = {"width": int(requested[0]), "height": int(requested[1])}
    if provider_pixels is None:
        return {"requested": req, "provider_output": None, "delivered": None, "match": False}
    got = {"width": int(provider_pixels[0]), "height": int(provider_pixels[1])}
    return {"requested": req, "provider_output": got, "delivered": dict(got), "match": got == req}


# P1 hotfix (#911): GPT Image 2.6 Sunburst takes only aspect_ratio + resolution (1k/2k/4k), never
# exact pixels. 2k 3:4 comes back as 1664×2224, not the 1536×2048 Lovart shows. For the
# Sunburst-pinned skills the lock is a ratio + long-side check, not an exact-pixel match.
RATIO_MODE = "ratio"
RATIO_TOLERANCE = Fraction(1, 100)
SUNBURST_MARK = "gpt-image-2.6-sunburst"


def is_sunburst(model: object) -> bool:
    return SUNBURST_MARK in str(model or "")


def ratio_error(requested: tuple[int, int], got: tuple[int, int]) -> Fraction:
    """|got ratio / target ratio - 1| as an exact fraction (no float edge at exactly 1%)."""
    tw, th = int(requested[0]), int(requested[1])
    gw, gh = int(got[0]), int(got[1])
    return Fraction(abs(gw * th - tw * gh), tw * gh)


def ratio_ok(requested: tuple[int, int], got: tuple[int, int] | None) -> bool:
    """Ratio error <= 1% and the long side is at least the target long side."""
    if got is None or int(got[0]) < 1 or int(got[1]) < 1:
        return False
    if ratio_error(requested, got) > RATIO_TOLERANCE:
        return False
    return max(int(got[0]), int(got[1])) >= max(int(requested[0]), int(requested[1]))


def reconcile_ratio(requested: tuple[int, int], provider_pixels: tuple[int, int] | None) -> dict:
    """Ratio-mode reconcile. Records the raw provider pixels.

    ``audit_file`` fits a passing file onto the lock after this returns.
    """
    out = reconcile(requested, provider_pixels)
    out["match"] = ratio_ok(requested, provider_pixels)
    out["mode"] = RATIO_MODE
    if provider_pixels is not None:
        out["ratio_error_pct"] = round(float(ratio_error(requested, provider_pixels)) * 100, 4)
    return out


# #924 user-visible copy. Two sentences only:
# - unread pixels: 出图尺寸未能核对
# - truly smaller, or the ratio / long-side check fails (including mixed edges): 出图尺寸低于预期
# Same ratio with a long side that is not shorter (1440×2560 against 1152×2048) is a pass:
# no notice, and no third sentence.
_BELOW = ("出图尺寸低于预期（实际 {w}×{h}），已按原图交付。",
          "Output is smaller than expected ({w}×{h}). Delivered as generated.")
_UNREAD = ("出图尺寸未能核对，已按原图交付。",
           "Output size could not be checked. Delivered as generated.")


def size_notice(requested: tuple[int, int] | None, provider: tuple[int, int] | None, mode: str = "") -> dict | None:
    """#924 note for a charged file, or None when the ratio rule passes.

    ``mode`` is unused: exact pixel equality is recorded by ``reconcile``, but the
    user-visible sentence follows the ratio rule. A same-ratio file whose long side
    is not shorter returns None.
    """
    del mode
    if provider is None:
        zh, en = _UNREAD
        return {"kind": "unread", "zh": zh, "en": en}
    got = (int(provider[0]), int(provider[1]))
    if requested is not None:
        req = (int(requested[0]), int(requested[1]))
        # A same-ratio file that covers the lock has no notice. An edge shorter
        # than the lock cannot be fitted without upscaling, so it is a notice.
        if ratio_ok(req, got) and got[0] >= req[0] and got[1] >= req[1]:
            return None
    w, h = got
    zh, en = _BELOW
    return {"kind": "size", "zh": zh.format(w=w, h=h), "en": en.format(w=w, h=h)}


def file_pixels(data: bytes) -> tuple[int, int] | None:
    """Pixel size of a downloaded provider file, or None when the bytes are not an image."""
    import io

    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            w, h = img.size
        if int(w) < 1 or int(h) < 1:
            return None
        return int(w), int(h)
    except Exception:  # noqa: BLE001 - unreadable bytes are a failed size check, not a delivery
        return None


def size_reject(requested: tuple[int, int], provider: tuple[int, int] | None) -> str:
    """The #924 notice as ``zh / en``, or '' when the ratio rule passes and there is no notice."""
    n = size_notice(requested, provider)
    if not n:
        return ""
    return f"{n['zh']} / {n['en']}"


def audit_file(data: bytes, requested: tuple[int, int], mode: str = "", *, save_format: str = "PNG") -> dict:
    """Read one provider file and reconcile it with the locked size. No network.

    ``mode == "ratio"`` accepts ratio error <= ``RATIO_TOLERANCE`` with long side >= target.
    A pass is then Lanczos-scaled to cover the lock and center-cropped to it.
    ``provider_output`` stays the raw size. ``delivered`` becomes the lock.
    A wider ratio, or a file smaller than the lock on either axis, is not resized.
    """
    got = file_pixels(data)
    out = reconcile_ratio(requested, got) if mode == RATIO_MODE else reconcile(requested, got)
    out["read_error"] = got is None
    if mode == RATIO_MODE and out.get("match") and got is not None:
        lock = (int(requested[0]), int(requested[1]))
        if (int(got[0]), int(got[1])) == lock:
            # Already the lock. Do not open or re-encode the file.
            out["fitted"] = data
            out["provider_output"] = {"width": lock[0], "height": lock[1]}
            out["delivered"] = {"width": lock[0], "height": lock[1]}
            out["crop_px"] = {"width": 0, "height": 0}
        else:
            try:
                fitted, info = cover_crop_to_lock(data, lock[0], lock[1], save_format=save_format)
            except CoverCropError as exc:
                # Keep the raw file if it cannot be read or fitted.
                out["match"] = False
                out["read_error"] = exc.read_error
            else:
                out["fitted"] = fitted
                out["provider_output"] = dict(info["raw"])
                out["delivered"] = dict(info["final"])
                out["crop_px"] = dict(info["crop_px"])
    # Exact pixels can differ while the #924 ratio rule still passes. That is not a user notice.
    notice = None if out["match"] else size_notice(requested, None if out["read_error"] else got, mode)
    out["notice"] = notice
    out["error"] = None if notice is None else f"{notice['zh']} / {notice['en']}"
    return out


def _block(model: str, w: int, h: int, submit: dict, *, why: str) -> dict:
    return {
        "status": "failed",
        "submitted": False,
        "generation_succeeded": False,
        "model": model,
        "requested_size": {"width": w, "height": h},
        "provider_submit": submit,
        "provider_output": None,
        "delivered_size": None,
        "error": why,
        "note": why,
    }


def _snap_sentence(submit: dict) -> str:
    if not submit.get("aspect_ratio") and not submit.get("size"):
        return "它的接口没有可提交的自定义宽高。"
    if submit.get("size") and submit.get("size") != "":
        extra = f"，并带上比例 {submit['aspect_ratio']}" if submit.get("aspect_ratio") else ""
        return f"它会提交 size={submit['size']}{extra}，不是只按请求像素。"
    bits = []
    if submit.get("aspect_ratio"):
        bits.append(f"比例 {submit['aspect_ratio']}")
    if submit.get("resolution"):
        bits.append(f"分辨率 {submit['resolution']}")
    return "它只会改成" + "、".join(bits) + "，不是目标像素。"


def linkedin_fallback_block(args: dict, failed: str) -> dict:
    """A failed linkedin-banner call is not retried on a model that would snap the canvas."""
    wh = pixels_of(args) or (1584, 396)
    why = (f"没有提交：{failed} 失败后，没有改用不能输出 {wh[0]}×{wh[1]} 的模型，也没有拉伸。"
           f" / Not submitted: after {failed} failed, no model that cannot output {wh[0]}×{wh[1]} was substituted.")
    return _block(str(failed), wh[0], wh[1], {}, why=why)


def linkedin_decision(args: dict, catalog: dict, _cfg: dict) -> dict:
    """Auto keeps a schema-exact model. A named incompatible model is refused before submit."""
    wh = pixels_of(args)
    skill = str(args.get("skill") or SKILL)
    if wh is None:
        why = (f"没有提交：{skill} 没有可用的宽高，没有生成。 / Not submitted: {skill} had no pixel size.")
        return {"block": _block("", 0, 0, {}, why=why)}
    w, h = wh
    feature = running_feature(args)
    named = str(args.get("model") or "")
    if named:
        schema = _schema((catalog or {}).get(named))
        submit = provider_submit(schema, w, h, named) if schema else {}
        if not accepts_exact_pixels(schema, w, h, named):
            detail = _snap_sentence(submit)
            why = (f"没有提交：{named} 不能输出 {w}×{h}。{detail}没有换模型，也没有拉伸。"
                   f" / Not submitted: {named} cannot output {w}×{h}. No model was substituted and the image was not stretched.")
            return {"block": _block(named, w, h, submit, why=why)}
        kept = {**args, "size_lock": True, "size_candidates": [named]}
        return {"args": kept, "choice": {
            "model": named, "auto": False, "category": "user",
            "reason": {"zh": "你指定了这个模型，并且它的 size 能提交这个宽高",
                       "en": "you named this model, and its size field can submit these pixels"},
            "requested_size": {"width": w, "height": h},
            "provider_submit": submit,
        }}
    prefer = VERIFIED[feature]
    schema = _schema((catalog or {}).get(prefer))
    # Not the Lovart dropdown. The id is used only while this schema makes the adapter
    # submit the exact size string. _cfg is the curated config, unused on purpose:
    # membership there is the picker, not proof of a pixel size. The page still
    # drops the id when the user has turned that model off.
    if not accepts_exact_pixels(schema, w, h, prefer):
        why = (f"没有提交：模型列表里没有能按 {w}×{h} 提交 size 的{('图片编辑' if feature == 'image_edit' else '文生图')}模型。"
               f"没有改用只会改比例的模型。 / Not submitted: no listed model can submit size {w}*{h}. "
               "A ratio-only model was not substituted.")
        return {"block": _block("", w, h, {}, why=why)}
    submit = provider_submit(schema, w, h, prefer)
    out = {k: v for k, v in args.items() if k not in ("model", "auto_model", "edit_model")}
    out["size_lock"] = True
    out["size_candidates"] = [prefer]
    choice = {
        "model": prefer, "auto": True, "category": "skill_size", "skill": skill,
        "reason": {"zh": f"{skill} 需要 {w}×{h}，{prefer} 的 size 字段能按这个宽高提交",
                   "en": f"{skill} needs {w}×{h}, and {prefer} accepts that exact size"},
        "requested_size": {"width": w, "height": h},
        "provider_submit": submit,
    }
    if feature == "image_edit":
        out["edit_model"] = prefer
        choice["edit_model"] = prefer
    else:
        out["model"] = prefer
    return {"args": out, "choice": choice}
