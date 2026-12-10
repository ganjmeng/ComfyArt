"""Shared native reference-video route for the agent quote and provider request."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING
import hashlib
import os
import secrets
import time
from typing import Callable

from . import wavespeed

FEATURE = "reference_to_video"
CONTRACT = "_reference_video"
REFUSAL = "_reference_video_refused"
IMAGE_FORMAT_REFUSED = "referenceVideoImageFormat"
REFS = ("reference_videos", "reference_images", "reference_audios")
PUBLISHED_DURATION_PROFILE = "reference_duration_plus_output"
_RELAY_LIFETIME = 180
_MAX_RELAY_CONTRACTS = 256
@dataclass
class RelayClaim:
    expires: float
    plan: dict
    chat_id: str
    turn: object
    user: str
    lease_check: Callable[[], bool] | None = None
    claimed: bool = False
    posting: bool = False
    holder: str = ""
    task: str = ""
    repriced_usd: float | None = None
    price_rejected: bool = False
    cancelled: bool = False

    def assert_active(self, user: str | None = None) -> None:
        from .bot_turns import ACTIVE_TURNS

        if (self.cancelled or self.expires <= time.monotonic() or ACTIVE_TURNS.get(self.chat_id) is not self.turn
                or self.turn.handle.stop_requested or (user is not None and self.user != user)
                or (self.lease_check is not None and not self.lease_check())):
            raise ReferenceVideoRefused()

    def mark_posting(self, holder: str) -> None:
        self.assert_active()
        self.holder = holder
        self.posting = True


_relay_contracts: dict[str, RelayClaim] = {}
INCOMPATIBLE_INPUTS = ("first_frame", "last_frame", "motion_video", "speech_audio", "scenes")
REFUSED = {
    "zh": "没有可用的模型能保留所选视频参考和画幅、时长、音频设置。未提交、未扣费。请调整设置后重新报价。",
    "en": "No available model can preserve these video references and aspect ratio, duration, and audio settings. Nothing was submitted or charged. Change the settings and request a new quote.",
}


class ReferenceVideoRefused(ValueError):
    def __init__(self):
        super().__init__(REFUSED["zh"] + " / " + REFUSED["en"])

    def result(self) -> dict:
        return {"status": "failed", "submitted": False, "generation_succeeded": False,
                "kind": "referenceVideoUnsupported", "fallback_blocked": True, "error": str(self)}


def price_refused() -> dict:
    return {**ReferenceVideoRefused().result(), "error":
            "无法在已确认的价格上限内执行视频生成，或供应商未返回价格。未提交、未扣费。"
            " / The exact video price was unavailable or above the confirmed limit. Nothing was submitted or charged."}


def missing_source(args: dict, active_skill: str = "") -> bool:
    from ..bot.skill_output import SOURCE_VIDEO_SKILLS, resolve

    return not args.get("reference_videos") and any(
        resolve(skill) in SOURCE_VIDEO_SKILLS for skill in (active_skill, args.get("skill"))
    )


def source_needed() -> dict:
    return {"status": "needs_input", "submitted": False, "fallback_blocked": True,
            "kind": "referenceVideoNeeded",
            "error": "请先上传源视频。未报价、未提交。 / Upload the source video before requesting a quote. Nothing was submitted."}


def requested(args: dict) -> bool:
    return bool(args.get("reference_videos")) or "generate_audio" in args


async def catalog() -> dict:
    try:
        return await wavespeed.catalog()
    except wavespeed.WaveSpeedError:
        return {}


def _duration_supported(spec: dict, duration: int) -> bool:
    options = spec.get("enum")
    if options and duration not in options and str(duration) not in options:
        return False
    return wavespeed._clamp(spec, duration) == duration


def _native_fields(props: dict, references: dict[str, list[str]], audio: bool | None) -> bool:
    for field, values in references.items():
        if not values:
            continue
        spec = props.get(field)
        if not isinstance(spec, dict) or spec.get("type") not in (None, "array"):
            return False
        limit = spec.get("maxItems")
        if type(limit) is int and len(values) > limit:
            return False
    if audio is not None:
        spec = props.get("generate_audio")
        if not isinstance(spec, dict) or spec.get("type") not in (None, "boolean"):
            return False
        if spec.get("enum") and not any(value is audio for value in spec["enum"]):
            return False
    return True


def _supports(props: dict, plan: dict) -> bool:
    ratio = props.get("aspect_ratio", {}).get("enum") or []
    duration = props.get("duration")
    resolutions = props.get("resolution", {}).get("enum") or []
    return (
        plan["ratio"] in ratio
        and isinstance(duration, dict) and _duration_supported(duration, plan["duration"])
        and (plan["resolution"] is None or plan["resolution"] in resolutions)
        and _native_fields(props, plan["references"], plan["generate_audio"])
    )


def select(args: dict, catalog: dict, config: dict | None = None) -> dict:
    """Pick the first enabled model that preserves the requested native parameters."""
    references = {field: args.get(field, []) for field in REFS}
    if (not references["reference_videos"] or any(args.get(field) for field in INCOMPATIBLE_INPUTS)
            or any(not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values)
                   for values in references.values())):
        raise ReferenceVideoRefused()
    audio = args.get("generate_audio")
    if ("generate_audio" in args and type(audio) is not bool) or (audio is False and references["reference_audios"]):
        raise ReferenceVideoRefused()
    ratio = args.get("ratio")
    duration = args.get("duration")
    resolution = args.get("resolution")
    if (not isinstance(ratio, str) or type(duration) is not int or duration <= 0
            or (resolution is not None and not isinstance(resolution, str))):
        raise ReferenceVideoRefused()
    from .auto_models import named_or_none

    configured = (config or wavespeed.load_config())["features"].get(FEATURE, {})
    registered = [model["id"] for model in configured.get("models", [])]
    named = named_or_none(args.get("model"))
    ordered = [named] if named else list(dict.fromkeys([configured.get("default"), *registered]))
    for model in ordered:
        if model not in registered:
            continue
        schema = wavespeed._schema(catalog.get(model))
        props = schema.get("properties") or {}
        tier = props.get("resolution") or {}
        tiers = tier.get("enum") or []
        chosen_resolution = resolution
        if resolution is None and tiers:
            chosen_resolution = tier.get("default") if tier.get("default") in tiers else tiers[0]
        plan = {"model": model, "ratio": ratio, "duration": duration,
                "resolution": chosen_resolution, "generate_audio": audio, "references": references}
        if _supports(props, plan):
            return plan
    raise ReferenceVideoRefused()


def prepare(args: dict, catalog: dict | None = None, chat_id: str = "") -> dict:
    """Freeze the route in the canonical plan key and normalize its logical parameters."""
    plan = select(args, wavespeed.cached_models() if catalog is None else catalog)
    if chat_id:
        from .bot_turns import delivered_user_reference_map

        uploaded = delivered_user_reference_map(chat_id)
        sources = {}
        for field, role in zip(REFS, ("video", "image", "audio")):
            sources[field] = []
            for source_id in plan["references"][field]:
                known = uploaded.get(source_id)
                if not known or known["kind"] != role:
                    raise ReferenceVideoRefused()
                sources[field].append(known["src"])
        plan["sources"] = sources
    profile = pricing_profile(plan["model"])
    if profile:
        plan["price_profile"] = profile["kind"]
        cap = published_cap(plan, profile)
        if cap is not None:
            hashes = _source_hashes(plan)
            if hashes is None:
                cap = None
            else:
                plan["source_sha256"] = hashes
        plan["price_cap_usd"] = cap
    prepared = {**args, "model": plan["model"], "ratio": plan["ratio"], "duration": plan["duration"], CONTRACT: plan}
    if plan["resolution"] is not None:
        prepared["resolution"] = plan["resolution"]
    return prepared


def _source_hashes(plan: dict) -> dict[str, list[str]] | None:
    hashes = {}
    for field, sources in plan["sources"].items():
        hashes[field] = []
        for source in sources:
            path = wavespeed._local_path(source)
            if not path or not os.path.isfile(path):
                return None
            try:
                with open(path, "rb") as source_file:
                    hashes[field].append(hashlib.file_digest(source_file, "sha256").hexdigest())
            except OSError:
                return None
    return hashes


def pricing_profile(model: str) -> dict:
    return wavespeed.load_config().get("reference_video_pricing", {}).get(model, {})


def _mixed_image_requirements(plan: dict, profile: dict) -> tuple[str, list[str]] | None:
    image_refs = plan["references"]["reference_images"]
    mixed = profile.get("mixed_images") or {}
    sources = (plan.get("sources") or {}).get("reference_images") or []
    if (
        not mixed.get("qualification") or len(sources) != len(image_refs)
        or len(image_refs) > mixed["max_images"]
        or len(plan["references"]["reference_videos"]) != mixed["reference_video_count"]
        or any(plan[field] != mixed[field] for field in ("resolution", "ratio", "duration"))
    ):
        return None
    return mixed["image_format"], sources


def _qualified_image_sources(plan: dict, profile: dict) -> bool:
    if not plan["references"]["reference_images"]:
        return True
    requirements = _mixed_image_requirements(plan, profile)
    if requirements is None:
        return False
    image_format, sources = requirements

    from PIL import Image

    for source in sources:
        path = wavespeed._local_path(source)
        if not path:
            return False
        try:
            with Image.open(path, formats=(image_format,)) as image:
                image.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError):
            return False
    return True


def image_format_refusal(plan: dict) -> dict | None:
    """Explain a readable format mismatch within the published mixed-reference scope."""
    if plan.get("price_profile") != PUBLISHED_DURATION_PROFILE or plan.get("price_cap_usd") is not None:
        return None
    requirements = _mixed_image_requirements(plan, pricing_profile(plan["model"]))
    if requirements is None:
        return None
    expected_format, sources = requirements
    from PIL import Image

    mismatches = []
    for index, source in enumerate(sources, 1):
        path = wavespeed._local_path(source)
        if not path:
            return None
        try:
            with Image.open(path) as image:
                actual_format = image.format
                image.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError):
            return None
        if actual_format != expected_format:
            mismatches.append((index, actual_format))
    if not mismatches:
        return None

    zh_refs = "、".join(f"第 {index} 张（{actual}）" for index, actual in mismatches)
    en_refs = ", ".join(f"#{index} ({actual})" for index, actual in mismatches)
    messages = {
        "zh": f"视频参考图中，{zh_refs} 的格式与报价要求不同。请使用 {expected_format} 参考图后重新报价。未提交，未扣费。",
        "en": (f"Video reference images {en_refs} do not match the required format. "
               f"Use {expected_format} images and request a new quote. Nothing was submitted or charged."),
    }
    return {
        **ReferenceVideoRefused().result(), "kind": IMAGE_FORMAT_REFUSED,
        "error": messages["zh"] + " / " + messages["en"], "user_message": messages,
        "expected_format": expected_format,
        "image_positions": [index for index, _ in mismatches],
    }


def published_cap(plan: dict, profile: dict) -> float | None:
    """Price only a local, measurable source using the provider's published billing units."""
    rate = profile.get("published_usd_per_second", {}).get(plan["resolution"])
    refs = (plan.get("sources") or {}).get("reference_videos") or []
    if (profile.get("kind") != PUBLISHED_DURATION_PROFILE or rate is None or not refs
            or plan["generate_audio"] is not profile.get("generate_audio")
            or plan["references"].get("reference_audios") or not _qualified_image_sources(plan, profile)):
        return None
    import av
    from .bot_media import MEDIA_ERRORS, video_duration

    floor = Decimal(profile["reference_seconds_minimum"])
    ceiling = Decimal(profile["reference_seconds_maximum"])
    seconds = Decimal(0)
    for source in refs:
        path = wavespeed._local_path(source)
        if not path or os.path.splitext(path)[1].lower() not in profile["reference_formats"]:
            return None
        try:
            if not os.path.isfile(path) or not 0 < os.path.getsize(path) <= profile["reference_size_maximum_bytes"]:
                return None
            with av.open(path, options={"protocol_whitelist": "file"}) as container:
                if not container.streams.video:
                    return None
                duration = max(video_duration(container), (container.duration or 0) / av.time_base)
        except MEDIA_ERRORS:
            return None
        duration = Decimal(str(duration))
        if not duration.is_finite() or not 0 < duration <= ceiling:
            return None
        seconds += max(floor, duration)
    if seconds > ceiling or seconds + plan["duration"] > profile["combined_seconds_maximum"]:
        return None
    billable_seconds = seconds.to_integral_value(rounding=ROUND_CEILING) + plan["duration"]
    return float(billable_seconds * Decimal(rate))


def priced_fields(plan: dict) -> dict:
    """Keep the plan selectors without transmitting source assets."""
    fields = {"ratio": plan["ratio"], "duration": plan["duration"]}
    if plan["resolution"] is not None:
        fields["resolution"] = plan["resolution"]
    if plan["generate_audio"] is not None:
        fields["generate_audio"] = plan["generate_audio"]
    if not plan.get("price_profile"):
        for field, source_ids in plan["references"].items():
            if source_ids:
                fields[field] = [f"ref-{index}" for index in range(1, len(source_ids) + 1)]
    return fields


def sealed(plan: dict, chat_id: str) -> dict:
    """A short-lived relay claim restricts the request and never bypasses price approval."""
    from . import chat_store
    from .bot_turns import ACTIVE_TURNS

    now = time.monotonic()
    for nonce, issued in tuple(_relay_contracts.items()):
        if issued.expires <= now:
            del _relay_contracts[nonce]
    chat = chat_store.get_chat(chat_id)
    turn = ACTIVE_TURNS.get(chat_id)
    if len(_relay_contracts) >= _MAX_RELAY_CONTRACTS or chat is None or turn is None:
        raise ReferenceVideoRefused()
    issued = RelayClaim(now + _RELAY_LIFETIME, plan, chat_id, turn, chat["user"],
                        lease_check=turn.run_lease_check)
    issued.assert_active()
    nonce = secrets.token_urlsafe(32)
    _relay_contracts[nonce] = issued
    return {**plan, "seal": nonce}


def _lookup(plan: dict, user: str | None = None) -> RelayClaim:
    nonce = plan.get("seal")
    issued = _relay_contracts.get(nonce) if isinstance(nonce, str) else None
    if issued is None or issued.claimed or issued.plan != {key: value for key, value in plan.items() if key != "seal"}:
        raise ReferenceVideoRefused()
    issued.assert_active(user)
    return issued


def claim(plan: dict, user: str | None = None) -> RelayClaim:
    # There is no await between checking and consuming the nonce.
    issued = _lookup(plan, user)
    issued.claimed = True
    return issued


def finish(plan: dict) -> RelayClaim | None:
    """Revoke the relay and return any trusted provider handoff record."""
    issued = _relay_contracts.pop(plan["seal"], None)
    if issued is not None:
        issued.cancelled = True
    return issued


def _same_source(expected: str, actual: str) -> bool:
    return (wavespeed._local_path(expected) or expected) == (wavespeed._local_path(actual) or actual)


def validate_provider_inputs(inputs: dict, schema: dict, model: str, user: str | None = None) -> None:
    """A browser relay contract can only restrict the normal provider request."""
    plan = inputs.get(CONTRACT)
    if not isinstance(plan, dict):
        raise ReferenceVideoRefused()
    _lookup(plan, user)
    refs = plan.get("references")
    sources = plan.get("sources") or {}
    if not isinstance(refs, dict) or set(refs) != set(REFS):
        raise ReferenceVideoRefused()
    for field, source_ids in refs.items():
        values = inputs.get(field, [])
        if (not isinstance(source_ids, list) or not isinstance(values, list)
                or len(source_ids) != len(values) or any(not isinstance(value, str) or not value for value in values)
                or any(expected and not _same_source(expected, actual)
                       for expected, actual in zip(sources.get(field, []), values))):
            raise ReferenceVideoRefused()
    fields = ("model", "ratio", "duration", "resolution", "generate_audio")
    if any(field not in plan for field in fields) or not refs["reference_videos"]:
        raise ReferenceVideoRefused()
    audio = plan["generate_audio"]
    holder = inputs.get("_reference_video_holder")
    if not isinstance(holder, str) or not holder.startswith("shape:") or not holder[6:]:
        raise ReferenceVideoRefused()
    params = {} if audio is None else {"generate_audio": audio}
    if (inputs.get("feature") != FEATURE or model != plan["model"] or inputs.get("model") != model
            or any(inputs.get(field) != plan[field] for field in ("ratio", "duration", "resolution"))
            or type(inputs.get("duration")) is not int or type(plan["duration"]) is not int
            or (audio is not None and type(audio) is not bool)
            or (inputs.get("params") or {}) != params
            or (audio is not None and (inputs.get("params") or {}).get("generate_audio") is not audio)
            or any(inputs.get(field) for field in (
                "custom", "image", "images", "video", "audio", "last_image", "width", "height", "size",
                "paste", "control", "controls", *INCOMPATIBLE_INPUTS))
            or not _supports(schema.get("properties") or {}, plan)):
        raise ReferenceVideoRefused()
    profile = pricing_profile(model)
    if plan.get("price_profile") != profile.get("kind"):
        raise ReferenceVideoRefused()
    if profile:
        price_cap = plan.get("price_cap_usd")
        hashes = plan.get("source_sha256")
        if (inputs.get("confirmed") is not True or price_cap is None or price_cap != published_cap(plan, profile)
                or hashes is None or hashes != _source_hashes(plan)):
            raise ReferenceVideoRefused()


def validate_provider_payload(plan: dict, payload: dict) -> None:
    if (
        payload.get("aspect_ratio") != plan["ratio"]
        or payload.get("duration") != plan["duration"]
        or payload.get("resolution") != plan["resolution"]
        or (plan["generate_audio"] is not None and payload.get("generate_audio") is not plan["generate_audio"])
        or any(len(payload.get(field) or []) != len(refs) for field, refs in plan["references"].items())
    ):
        raise ReferenceVideoRefused()
