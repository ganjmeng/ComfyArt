"""WaveSpeed cloud provider: runs ComfyArt generation on api.wavespeed.ai instead of local ComfyUI models.

The frontend queues a pseudo graph {"ws": {"class_type": "WaveSpeedRun", "inputs": {...}}}; this module
submits it to WaveSpeed, polls the result, downloads outputs into ComfyUI's output folder and answers in
ComfyUI /history shape so the existing job flow is unchanged. The API key comes from the
WAVESPEED_API_KEY environment variable (wins) or the key saved in Settings (a 0600 file in the ComfyUI user
directory). It is never logged, and the browser only ever sees whether it is set and its last 4 characters.
"""

import asyncio
import hashlib
import io
import json
import logging
import math
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid
from fractions import Fraction
from functools import partial
from typing import NamedTuple

import aiohttp
import folder_paths
from aiohttp import web

from . import gen_ledger, gif_image, refprep, svg_image
from ._common import app_path, error, json_body, routes
from .bot_media import frame_has_alpha, frame_image, playback_audio, playback_frames, playback_video

log = logging.getLogger("comfyart.wavespeed")

DEFAULT_BASE = "https://api.wavespeed.ai"


def _base() -> str:
    return (os.environ.get("WAVESPEED_BASE_URL") or DEFAULT_BASE).rstrip("/")


CONFIG = os.path.join(os.path.dirname(__file__), "wavespeed_models.json")
CURATED = os.path.join(os.path.dirname(__file__), "curated_models.json")
CATALOG_TTL = 24 * 3600
POLL_MIN = 2.0
POLL_MAX_BACKOFF = 15.0
# Image and non-image jobs share a 30 min wall-clock cap (env can still override each).
# Past the cap a submitted job is not failed: polling continues until WaveSpeed completes or fails.
IMAGE_JOB_TIMEOUT = float(os.environ.get("WAVESPEED_IMAGE_JOB_TIMEOUT") or 30 * 60)
JOB_TIMEOUT = float(os.environ.get("WAVESPEED_JOB_TIMEOUT") or 30 * 60)


def _job_timeout_for(job: dict) -> float:
    """Wall-clock cap for one WaveSpeed prediction (from submit / resume)."""
    feature = str(job.get("feature") or "")
    if feature and feature_kind(feature) in ("image", "image_tools"):
        return IMAGE_JOB_TIMEOUT
    return JOB_TIMEOUT


ANNOTATED = re.compile(r"^(.+) \[(input|output|temp)\]$")
SUBFOLDER = "wavespeed"

_catalog: dict = {"at": 0.0, "models": {}}
_jobs: dict[str, dict] = {}
_uploaded: dict[tuple[str, bytes, int], str] = {}

# #425: WaveSpeed catalog `base_price` is sometimes the cheapest tier, not the schema-default
# run. pruna-ai/p-image/ideogram lists $0.003 (thinking="very low") while schema default
# thinking="high" — and a prompt-only submit — quotes and bills $0.015. Product (YohakuX
# 2026-10-30): catalog + cost display follow the actual quote. Verified against
# POST /api/v3/model/price with defaults and with thinking omitted.
CATALOG_PRICE_FIXES = {
    "pruna-ai/p-image/ideogram": 0.015,
}


def base_price_of(model_id: str, meta: dict | None = None) -> float | None:
    """USD for the schema-default run: #425 override when set, else catalog `base_price`."""
    if model_id in CATALOG_PRICE_FIXES:
        return float(CATALOG_PRICE_FIXES[model_id])
    if not meta:
        return None
    v = meta.get("base_price")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def apply_catalog_price_fixes(models: dict) -> dict:
    """Patch `base_price` for known WaveSpeed catalog mismatches (#425)."""
    for mid, price in CATALOG_PRICE_FIXES.items():
        row = models.get(mid)
        if isinstance(row, dict):
            models[mid] = {**row, "base_price": price}
    return models


class WaveSpeedError(Exception):
    def __init__(self, message: str, status: int = 502, confirm: float | None = None, seg_splits: int | None = None, seg_capped: bool = False, estimate: bool = False, tier: str = "", kind: str | None = None, unpriced: bool = False, charged: float | None = None, gif_note: str = "", model: str = "", gif: dict | None = None, model_choice: dict | None = None):
        super().__init__(message)
        self.charged = charged  # #174: kind 'timeout' — the quoted price that may have been charged (None: unknown)
        self.unpriced = unpriced  # #159: no price for the submitted tier; the dialog shows no amount
        self.estimate = estimate  # #159: the price API failed; the dialog says 「估算价」/'Estimated'
        self.tier = tier  # #159: the tier that will be submitted, e.g. '480p · 5s'
        self.gif_note = gif_note  # #825: bilingual still→GIF / frame note for the confirm dialog
        self.gif = gif  # effective frame_count / frame_duration_ms already on this request, plus an asked value only when one was sent
        self.model = model  # #825: the id that will be submitted, so confirm matches the route
        self.model_choice = model_choice  # #825: Auto · reason payload for the gen card
        self.status = status
        # #155: what the UI shows instead of the raw WaveSpeed text (insufficientCredit, moderation, rateLimit, invalidKey, failed)
        self.kind = kind
        self.task_id: str | None = None  # #712: set when a task id was obtained (shown in the UI copy)
        self.confirm = confirm
        self.seg_splits = seg_splits  # #135: 「识别加最多 N 次分割」 in the confirm dialog
        self.seg_capped = seg_capped  # True: N is the upper bound (nothing recognised yet, caption included)


KEY_FILE = "wavespeed_key.json"


def _key_path() -> str:
    return app_path(KEY_FILE)


def _saved_key() -> str:
    try:
        with open(_key_path(), encoding="utf-8") as f:
            return str(json.load(f).get("key") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


def _save_key(key: str) -> None:
    path = _key_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"key": key}, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _delete_key() -> None:
    try:
        os.remove(_key_path())
    except FileNotFoundError:
        pass


def key_source() -> tuple[str, str]:
    """(key, source): the environment variable wins over the key saved in Settings."""
    env = os.environ.get("WAVESPEED_API_KEY", "").strip()
    if env:
        return env, "env"
    saved = _saved_key()
    return (saved, "settings") if saved else ("", "none")


def has_key() -> bool:
    return bool(key_source()[0])


def _key() -> str:
    key = key_source()[0]
    if not key:
        raise WaveSpeedError("WaveSpeed needs an API key: add one in Settings > WaveSpeed API key or set WAVESPEED_API_KEY", 400)
    return key


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_key()}"}


def load_curated() -> dict:
    """feature -> {"needs": [...], "models": [ids], "default"?: id} from api/curated_models.json (#95);
    default = the explicit "default" (#134), else the first id."""
    with open(CURATED, encoding="utf-8") as f:
        return json.load(f)["features"]


def model_defaults(model: str) -> dict:
    """Request fields filled in when a job leaves them unset (#134): a feature's 'default_params' for its 'default' model
    (#189: none for the GPT Image defaults, so quality is left to the model default). Keyed by the single 'default' value, so a switch is one edit."""
    out: dict = {}
    for cur in load_curated().values():
        if model and cur.get("default") == model:
            out.update(cur.get("default_params") or {})
    return out


def apply_curation(cfg: dict, curated: dict) -> dict:
    """Narrow each curated feature to exactly the curated ids (in order; default = "default" if set, else first)."""
    for name, cur in curated.items():
        feature = cfg["features"].get(name)
        if feature is None or not cur.get("models"):
            continue
        old = {m["id"]: m for m in feature["models"]}
        feature["models"] = [old.get(i, {"id": i}) for i in cur["models"] + cur.get("more", [])]
        feature["default"] = cur["default"] if cur.get("default") in cur["models"] + cur.get("more", []) else cur["models"][0]
        # #134: a default from 'more' (flare edit) is still offered in the agent's recommended view
        feature["recommended"] = list(cur["models"]) + ([feature["default"]] if feature["default"] not in cur["models"] else [])
    return cfg


def load_config() -> dict:
    with open(CONFIG, encoding="utf-8") as f:
        return apply_curation(json.load(f), load_curated())


def feature_of(tool_or_feature: str) -> str:
    cfg = load_config()
    if tool_or_feature in cfg["features"]:
        return tool_or_feature
    return cfg["tool_features"].get(tool_or_feature, "")


# #155: WaveSpeed error codes (https://wavespeed.ai/docs/error-codes): 1407 insufficient_credits, 1200 content moderation
CODE_INSUFFICIENT = 1407
CODE_MODERATION = 1200
TOP_UP_URL = "https://wavespeed.ai/top-up"


def error_kind(status: int | None, code=None, msg: str = "") -> str:
    """Map an HTTP status / WaveSpeed code / message to the UI error kind shown in zh + en (never the raw text)."""
    low = (msg or "").lower()
    try:
        code = int(code) if code is not None else None
    except (TypeError, ValueError):
        code = None
    if status == 402 or code == CODE_INSUFFICIENT or ("insufficient" in low and ("balance" in low or "credit" in low)):
        return "insufficientCredit"
    if code == CODE_MODERATION or "sensitive" in low or "moderation" in low:
        return "moderation"
    if status == 429 or code == 429:
        return "rateLimit"
    if status == 401:
        return "invalidKey"
    # #872: model offline / unavailable — eligible for registered Flare fallback
    if "offline" in low or "model is unavailable" in low or "model unavailable" in low:
        return "modelOffline"
    if status is not None and status >= 500:
        return "failed"  # server 5xx → fallback-eligible
    return "failed"


def _status_error(status: int, body) -> WaveSpeedError:
    msg = ""
    code = None
    if isinstance(body, dict):
        msg = str(body.get("message") or (body.get("data") or {}).get("error") or "")
        code = body.get("code") if body.get("code") != status else None
    kind = error_kind(status, code, msg)
    if status == 401:
        return WaveSpeedError("WaveSpeed rejected the API key (401): check it in Settings > WaveSpeed API key", 401, kind="invalidKey")
    if kind == "insufficientCredit":
        return WaveSpeedError(f"WaveSpeed account balance is too low, nothing was charged; top up at {TOP_UP_URL}", 402, kind=kind)
    if status == 429:
        return WaveSpeedError("WaveSpeed rate limit reached (429): try again shortly", 429, kind=kind)
    return WaveSpeedError(f"WaveSpeed request failed ({status}) {msg}".strip(), 502 if status >= 500 else status, kind=kind)


def _task_error(status: str, data: dict) -> WaveSpeedError:
    """A failed task: keep the detail for logs/Agent, tag the kind for the UI (#155)."""
    err = str(data.get("error") or "")
    kind = error_kind(None, data.get("code"), err)
    if kind == "insufficientCredit":
        return WaveSpeedError(f"WaveSpeed account balance is too low, nothing was charged; top up at {TOP_UP_URL}", 402, kind=kind)
    return WaveSpeedError(f"WaveSpeed task {status}: {err or 'unknown error'}", kind=kind)


async def _json(res: aiohttp.ClientResponse):
    try:
        return await res.json(content_type=None)
    except (ValueError, aiohttp.ContentTypeError):
        return None


async def _fetch_models(session: aiohttp.ClientSession) -> dict:
    async with session.get(f"{_base()}/api/v3/models") as res:
        body = await _json(res)
        if res.status >= 400:
            raise _status_error(res.status, body)
    data = body.get("data") if isinstance(body, dict) else body
    return {m["model_id"]: m for m in data or [] if isinstance(m, dict) and "model_id" in m}


def cached_models() -> dict:
    """The in-process catalog snapshot, or {} if it has not been fetched yet."""
    models = _catalog.get("models")
    return models if isinstance(models, dict) else {}


async def catalog(refresh: bool = False) -> dict:
    """WaveSpeed model metadata (price, schema), cached 24h; falls back to the stale cache on failure."""
    if refresh or not _catalog["models"] or time.time() - _catalog["at"] > CATALOG_TTL:
        try:
            async with aiohttp.ClientSession(headers=_headers()) as session:
                _catalog["models"] = apply_catalog_price_fixes(await _fetch_models(session))
            _catalog["at"] = time.time()
            _catalog.pop("stale", None)
        except (TimeoutError, aiohttp.ClientError, WaveSpeedError) as e:
            if not _catalog["models"]:
                raise WaveSpeedError(f"could not load the WaveSpeed model list: {e}")
            _catalog["stale"] = True
    return _catalog["models"]


def _schema(meta: dict | None) -> dict:
    try:
        return meta["api_schema"]["api_schemas"][0]["request_schema"] or {}
    except (KeyError, IndexError, TypeError):
        return {}


def _caps(schema: dict) -> dict:
    props = schema.get("properties") or {}
    out = {"inputs": [k for k in props if not k.startswith("enable_")]}
    for k in ("aspect_ratio", "resolution", "duration"):
        if props.get(k, {}).get("enum"):
            out[k + "s"] = props[k]["enum"]
    if props.get("quality", {}).get("enum"):
        out["qualities"] = props["quality"]["enum"]
    if props.get("complexity", {}).get("enum"):
        out["complexities"] = props["complexity"]["enum"]  # #825: low/medium/high, not a price pin
    if props.get("output_format", {}).get("enum"):
        out["output_formats"] = props["output_format"]["enum"]
    for key in ("frame_count", "frame_duration_ms"):
        spec = props.get(key) or {}
        rng = {dst: int(spec[src]) for src, dst in (("minimum", "min"), ("maximum", "max"), ("default", "default"))
               if isinstance(spec.get(src), (int, float)) and not isinstance(spec.get(src), bool)}
        if rng:
            out[key] = rng
    if "images" in props:
        out["max_images"] = props["images"].get("maxItems")
    if "loras" in props:
        out["max_loras"] = (props["loras"] or {}).get("maxItems")  # #202
    if (rng := duration_range(props)):
        out["duration_range"] = rng
    defaults = {k: props[k]["default"] for k in ("aspect_ratio", "resolution", "duration", "quality", "complexity", "output_format") if "default" in (props.get(k) or {})}
    if defaults:
        out["defaults"] = defaults
    return out


def duration_range(props: dict) -> dict | None:
    """#509: the length slider's min/max/step in seconds from a free numeric duration (or music_length_ms) field.
    None when the model has no such field (YuE2, MiniMax music-3.0: length follows the lyrics) or only an enum."""
    key, scale = ("duration", 1) if "duration" in props else ("music_length_ms", 1000) if "music_length_ms" in props else (None, 1)
    spec = props.get(key) or {}
    if not key or spec.get("enum") or spec.get("minimum") is None or spec.get("maximum") is None:
        return None
    step = spec.get("step") or spec.get("multipleOf") or (spec.get("x-step") if isinstance(spec.get("x-step"), (int, float)) else None) or scale
    out = {"min": spec["minimum"] / scale, "max": spec["maximum"] / scale, "step": max(step / scale, 1)}
    if isinstance(spec.get("default"), (int, float)):
        out["default"] = spec["default"] / scale
    return {k: int(v) if float(v).is_integer() else v for k, v in out.items()}


_GENERIC = {"text-to-image", "image-to-image", "edit", "image-edit", "text-to-video", "image-to-video"}


def short_label(model_id: str) -> str:
    """One-line picker name: vendor and generic task suffixes stripped (openai/gpt-image-2.5-flare/text-to-image -> gpt-image-2.5-flare)."""
    parts = model_id.split("/")[1:] or [model_id]
    while len(parts) > 1 and parts[-1] in _GENERIC:
        parts.pop()
    return " ".join(parts)


def subtitle(model_id: str, display_name: str | None) -> str:
    """Picker subtitle: WaveSpeed display name, else the model ID without its vendor prefix. Never the old local model name."""
    return display_name or model_id.split("/", 1)[-1]


_VENDORS = (("nano-banana", "Nano Banana"), ("gpt-image", "GPT Image"), ("seedream", "Seedream"), ("seedance", "Seedance"),
            ("uni-v1", "Luma"), ("flux", "Flux"), ("qwen-image", "Qwen-Image"), ("midjourney", "Midjourney"),
            ("krea", "Krea"), ("ideogram", "Ideogram"), ("recraft", "Recraft"), ("kling", "Kling"), ("veo", "Veo"), ("gemini-omni", "Gemini Omni"),
            ("wan-", "Wan"), ("vidu", "Vidu"), ("hailuo", "Hailuo"), ("minimax", "MiniMax"), ("ltx", "LTX"))


_DISPLAY: dict | None = None


def _display() -> dict:
    global _DISPLAY
    if _DISPLAY is None:
        with open(os.path.join(os.path.dirname(__file__), "model_display.json"), encoding="utf-8") as f:
            _DISPLAY = json.load(f)
    return _DISPLAY


def display_of(model_id: str) -> dict | None:
    """Lovart-style row (#95): display name + one-line zh/en description from api/model_display.json."""
    hit = next((row for row in _display()["families"] if row[0] in model_id), None)
    return {"name": hit[1], "blurb": {"zh": hit[2], "en": hit[3]}} if hit else None


def picker_order(feature: str, models: list[dict]) -> list[str]:
    """Dropdown order (#95 product ruling): the first curated id first, then Lovart's in-app order;
    recommended models are not pulled to the top. Features Lovart has no dropdown for keep config order.
    #134: an explicit feature default does not move in the dropdown (design rule); only Auto points at it."""
    order = _display()["lovart_order"].get({"text_to_image": "image", "image_edit": "image",
                                            "text_to_video": "video", "image_to_video": "video"}.get(feature, ""))
    if not order or not models:
        return [m["id"] for m in models]
    rank = {name: i for i, name in enumerate(order)}
    first = models[0]
    rest = sorted(models[1:], key=lambda m: rank.get(m.get("name") or "", len(rank)))
    return [first["id"]] + [m["id"] for m in rest]


def vendor_of(model_id: str) -> str:
    """Picker group like Lovart's dropdown (#95): model family, else the WaveSpeed vendor prefix."""
    low = model_id.lower()
    return next((name for key, name in _VENDORS if key in low), model_id.split("/", 1)[0])


async def grouped_models(refresh: bool = False) -> dict:
    """Curated models per feature, enriched with WaveSpeed price/description/capabilities."""
    cfg = load_config()
    try:
        meta = await catalog(refresh)
    except WaveSpeedError:
        meta = {}
    out = {}
    for name, feature in cfg["features"].items():
        models = []
        for entry in feature["models"]:
            m = meta.get(entry["id"]) or {}
            models.append({
                "id": entry["id"],
                "label": short_label(entry["id"]),
                "subtitle": subtitle(entry["id"], m.get("name")),
                "price": base_price_of(entry["id"], m),
                "desc": (m.get("description") or "")[:240],
                "local_equivalent": entry.get("local"),
                "default": entry["id"] == feature["default"],
                "recommended": entry["id"] in feature.get("recommended", [entry["id"]]),
                "vendor": vendor_of(entry["id"]),
                **(display_of(entry["id"]) or {}),
                **_caps(_schema(m)),
            })
        out[name] = {"default": feature["default"], "picker_order": picker_order(name, models), "types": feature["types"], "available": name not in cfg.get("pending_features", []), "models": models}
    return out


AUDIO_FEATURES = {"music", "sound_effect", "text_to_speech", "voice_clone", "transcribe"}
MODEL_KINDS = ("image", "image_tools", "video", "video_tools", "audio", "3d")
VIDEO_TOOLS = {"upscale_video", "remove_video_background"}


def feature_kind(name: str) -> str:
    if "3d" in name:
        return "3d"
    if name in VIDEO_TOOLS:  # own kind so "video" fits the 4000-char cap with 5 curated models (#95)
        return "video_tools"
    if "video" in name or name in ("motion_control", "lip_sync"):
        return "video"
    if name in AUDIO_FEATURES:
        return "audio"
    return "image" if name in ("text_to_image", "image_edit") else "image_tools"


def _compact_choices(v):
    """[3, 4, ..., 15] -> "3-15" so the video kind stays under the 4000-char cap (#95)."""
    if (isinstance(v, list) and len(v) >= 4 and all(isinstance(x, int) and not isinstance(x, bool) for x in v)
            and v == list(range(v[0], v[0] + len(v)))):
        return f"{v[0]}-{v[-1]}"
    return v


PAGE_BUDGET = 3800  # under the agent's 4000-char TOOL_RESULT_CAP (bot/_cli_common.py) with room for the wrapper


def _one_line(text: str, limit: int = 90) -> str:
    line = " ".join(str(text or "").split())
    line = line.split(". ")[0]
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _entry(m: dict) -> dict:
    """One list_models row: id, starting price (USD per run) and a one-line description."""
    return {"id": m["id"], "usd": m.get("price"), "desc": _one_line(m.get("desc") or m.get("subtitle") or "")}


def _size(obj) -> int:
    return len(json.dumps(obj, ensure_ascii=False))


def compact_models(grouped: dict, kind: str | None = None, tool_features: dict | None = None,
                   all_models: bool = False, page: int = 1) -> dict:
    """list_models output that fits the agent's 4000-char tool-result cap (#95, modelled on Lovart).

    No kind: each available feature's default plus the kinds to ask for. kind (image/video/audio/3d or a
    feature name): by default only each feature's recommended models (the curated set, default first) with
    a hint to page through the rest; all_models=True pages through every model, each page under the cap."""
    live = {n: f for n, f in grouped.items() if f.get("available", True)}
    if not kind:
        return {"defaults": {n: f["default"] for n, f in live.items()},
                "kinds": {k: [n for n in live if feature_kind(n) == k] for k in MODEL_KINDS},
                "hint": "call list_models with type image, image_tools, video, video_tools, audio, 3d or a feature name "
                        "for its recommended models; model_id=<id> for one model's params and quality tiers"}
    if tool_features and kind not in live and kind in tool_features:
        kind = tool_features[kind]  # a tool name (animate_image) means its feature (image_to_video)
    names = [kind] if kind in live else [n for n in live if feature_kind(n) == kind]
    if not names:
        raise WaveSpeedError(
            f"unknown type {kind!r}; use a kind ({', '.join(MODEL_KINDS)}), a feature name "
            f"({', '.join(live)}) or a tool name ({', '.join(t for t, f in (tool_features or {}).items() if f in live)})",
            400)
    tools: dict[str, list[str]] = {}
    for tool, feature in (tool_features or {}).items():
        tools.setdefault(feature, []).append(tool)
    # generate_video runs both text-to-video and image-to-video ids (src/models.ts VIDEO_MODELS)
    if "generate_video" in tools.get("image_to_video", []):
        tools.setdefault("text_to_video", []).insert(0, "generate_video")

    def head(n: str) -> dict:
        return {"tools": tools.get(n, []), "default": live[n]["default"], "total": len(live[n]["models"])}

    # the agent sees each feature's default first (#134: the explicit default, not the first dropdown row)
    every = [(n, m) for n in names for m in sorted(live[n]["models"], key=lambda m: m["id"] != live[n]["default"])]
    chosen = every if all_models else [(n, m) for n, m in every if m.get("recommended", True)]
    # default view: Chinese footer in the same style as the paged one (#95 EL ruling)
    hint = (f"共 {len(every)} 个，当前为推荐 {len(chosen)} 个，查看全部传 all=true、page=1"
            if len(chosen) < len(every) else None)

    def render(chunk: list, p: int, of: int) -> dict:
        feats: dict = {}
        for n, e in chunk:
            feats.setdefault(n, {**head(n), "models": []})["models"].append(e)
        out = {"page": p, "pages": of, "features": feats}
        # footer is always the last key so it renders at the bottom, single page included (#95 rulings)
        out["footer"] = f"共 {len(chosen)} 个，第 {p}/{of} 页" + (f"，翻页传 page={p + 1}" if p < of else "") \
            + (f"；{hint}" if hint else "")
        return out

    # greedy page packing over (feature, model) rows in feature order, every page under the cap
    pages: list[list] = [[]]
    for n, m in chosen:
        row = (n, _entry(m))
        if pages[-1] and _size(render(pages[-1] + [row], 999, 999)) > PAGE_BUDGET:
            pages.append([])
        pages[-1].append(row)
    if not all_models and len(pages) == 1:
        # single default page: features then a Chinese footer as the last key (#95 EL ruling)
        return {"features": render(pages[0], 1, 1)["features"],
                "footer": hint or f"共 {len(chosen)} 个，第 1/1 页"}
    if not 1 <= page <= len(pages):
        raise WaveSpeedError(f"page {page} out of range; {kind} has {len(pages)} page(s)", 400)
    return render(pages[page - 1], page, len(pages))


def model_details(grouped: dict, model_id: str) -> dict:
    """list_models(model_id=...): one model's features, price, params and quality tiers."""
    hits = [(n, m) for n, f in grouped.items() for m in f["models"] if m["id"] == model_id]
    if not hits:
        raise WaveSpeedError(f"unknown model {model_id!r}; call list_models with a type to see ids", 400)
    m = hits[0][1]
    out = {"id": m["id"], "features": [n for n, _ in hits], "usd": m.get("price"), "desc": str(m.get("desc") or "")[:1500]}
    for k in ("inputs", "durations", "aspect_ratios", "resolutions", "max_images"):
        if m.get(k):
            out[k] = _compact_choices(m[k])
    if m.get("duration_range"):
        out["duration_range"] = m["duration_range"]  # #509: generate_music clamps duration into it
    if m.get("qualities"):
        out["tiers"] = m["qualities"]
    for k in ("complexities", "output_formats", "frame_count", "frame_duration_ms"):
        if m.get(k):
            out[k] = m[k]
    return out


def _raw_feature_ids(feature: str) -> set[str]:
    """Ids in wavespeed_models.json before the Lovart dropdown narrows the list."""
    with open(CONFIG, encoding="utf-8") as f:
        raw = json.load(f)
    models = ((raw.get("features") or {}).get(feature) or {}).get("models") or []
    return {m["id"] for m in models if isinstance(m, dict) and m.get("id")}


def resolve_model(feature: str, model: str | None, *, size_lock: bool = False) -> str:
    config = load_config()
    cfg = config["features"].get(feature)
    if not cfg or feature in config.get("pending_features", []):
        raise WaveSpeedError(f"{feature or 'this tool'} is not available in cloud mode yet", 400)
    if not model or model in ("auto", "auto:video"):
        return cfg["default"]
    ids = [m["id"] for m in cfg["models"]]
    if model not in ids:
        # A skill size lock may name a catalog model that is not on the Lovart dropdown.
        # It stays out of the picker. Any other unknown id is still rejected.
        if size_lock and model in _raw_feature_ids(feature):
            return model
        valid = ", ".join(ids)
        raise WaveSpeedError(f"unknown model {model!r} for {feature}; valid ids: {valid} (default {cfg['default']})", 400)
    return model



def resolve_model_choice(feature: str, inputs: dict) -> tuple[str, dict | None]:
    """#825: Auto / omitted model → table choose(); named model → user choice with backend reason.
    Returns (model_id, model_choice_dict_or_None). structure_control / custom keep prior resolve_model path.

    #953: honor an already-routed model_choice (and auto_model) so an estimate/submit
    does not relabel a skill/Auto pick as「你指定了这个模型」just because the model id
    was filled in. The model that will run is unchanged.
    """
    from .auto_models import (AUTO_PICKED_REASON, choose, is_user_named_reason, named_or_none,
                              note, relabel_agent_filled_choice, skill_pin, skill_pin_reason)
    picked = inputs.get("model")
    if feature == "structure_control" and not picked:
        picked = _structure_pick(inputs)
        model = resolve_model(feature, picked, size_lock=bool(inputs.get("size_lock")))
        return model, None
    # Features without an auto_models table row fall back to resolve_model only.
    from .auto_models import load_table
    if feature not in load_table():
        model = resolve_model(feature, picked, size_lock=bool(inputs.get("size_lock")))
        return model, None
    incoming = inputs.get("model_choice") if isinstance(inputs.get("model_choice"), dict) else None
    size_lock = bool(inputs.get("size_lock"))
    named = named_or_none(picked if isinstance(picked, str) else None)
    incoming_mid = named_or_none(str(incoming.get("model") or "") if incoming else None)
    # Stale display metadata (a previous Auto pick still sitting on the shape) must not
    # override the model the user just selected. This is a PR routing fix, not #910.
    stale = bool(incoming and named and incoming_mid and named != incoming_mid)
    if stale:
        incoming = None
    # #953: comparing ids is not enough -- Auto off + picking the same id keeps the id but
    # changes the source. A cached Auto record is display metadata: unless the caller also
    # says Auto routed this request (auto_model), an explicit model is the user's current
    # pick and its source is manual. The model that runs is unchanged.
    if incoming and incoming.get("auto") is True and named and inputs.get("auto_model") is not True:
        incoming = None
    if incoming and (incoming.get("model") or incoming.get("auto") is not None):
        mid = incoming.get("model") or (picked if isinstance(picked, str) else None)
        model = resolve_model(feature, mid, size_lock=size_lock)
        choice = {**incoming, "model": model}
        if not choice.get("note"):
            try:
                choice = {**choice, "note": note(choice) if choice.get("model") else ""}
            except Exception:
                pass
        return model, choice
    # A model already filled in by Auto / a skill must keep auto copy, not the user-named reason.
    # Ignore auto_model when it arrived with a stale, mismatched model_choice.
    if named and (inputs.get("auto_model") is True) and not stale:
        model = resolve_model(feature, named, size_lock=size_lock)
        skill = str(inputs.get("skill") or "")
        if skill and skill_pin(skill):
            choice = {"model": model, "auto": True, "category": "skill", "skill": skill,
                      "reason": skill_pin_reason(skill)}
        elif skill:
            choice = {"model": model, "auto": True, "category": "skill_size", "skill": skill,
                      "reason": skill_pin_reason(skill)}
        else:
            choice = {"model": model, "auto": True, "category": "default",
                      "reason": dict(AUTO_PICKED_REASON)}
        choice = {**choice, "note": note(choice)}
        return model, choice
    masked = bool(inputs.get("mask") or inputs.get("mask_image") or inputs.get("region"))
    prompt = str(inputs.get("prompt") or "")
    # #1148: same size-lock rule as the tool path. Schema comes from the warm catalog only.
    choice = choose(feature, prompt, named, load_config(), masked=masked,
                    size_lock=size_lock, width=inputs.get("width"), height=inputs.get("height"),
                    ratio=inputs.get("ratio"), schemas=cached_models() or None)
    # resolve_model validates / applies size_lock; prefer choice model id
    model = resolve_model(feature, choice.get("model"), size_lock=size_lock)
    if model != choice.get("model"):
        choice = {**choice, "model": model}
    user_text = inputs.get("user_text") if isinstance(inputs.get("user_text"), str) else None
    if named:
        choice = relabel_agent_filled_choice(choice, inputs, user_text) or choice
        if is_user_named_reason(choice.get("reason")) and not user_text and inputs.get("skill"):
            # skill call without user text: agent-filled, not a user pick
            choice = relabel_agent_filled_choice(choice, inputs, "") or choice
    choice = {**choice, "note": note(choice)}
    return model, choice

# custom_workflow (cloud): a feature can run any WaveSpeed model; "fields" maps ComfyArt's values
# (the upstream @markers) onto that model's request fields.
MARKER_INPUTS = {"image", "image2", "base", "mask", "last", "audio", "video", "prompt", "lyrics", "size", "width", "height", "count", "seconds", "strength"}
MEDIA_MARKERS = {"image", "image2", "base", "mask", "last", "audio", "video"}
AUTO_FIELDS = {"image", "images", "mask_image", "prompt", "tags", "size", "aspect_ratio", "resolution", "duration",
               "music_length_ms", "last_image", "num_layers", "seed", "output_format", "text", "lyrics", "style", "voice", "voice_id", "language", "audio", "video", "strength", "denoise"}


def custom_model(model: str | None, meta: dict) -> str:
    if not isinstance(model, str) or "/" not in model:
        raise WaveSpeedError("custom workflow needs a WaveSpeed model id like owner/model", 400)
    if model not in meta:
        raise WaveSpeedError(f"WaveSpeed has no model {model!r}", 400)
    return model


def check_custom(spec: dict, required: list[str], optional: list[str], meta: dict) -> dict:
    """Validate a cloud custom workflow {model, fields: {"@marker": field}, params} for one feature."""
    errors: list[str] = []
    warnings: list[str] = []
    codes: list[dict] = []  # structured errors so the UI can localize them
    model = spec.get("model") if isinstance(spec, dict) else None
    try:
        custom_model(model, meta)
    except WaveSpeedError as e:
        code = "badModelId" if not (isinstance(model, str) and "/" in model) else "unknownModel"
        return {"ok": False, "errors": [str(e)], "warnings": [], "fields": {}, "codes": [{"code": code, "model": str(model or "")}]}
    schema = _schema(meta[model])
    props = schema.get("properties") or {}
    fields = {str(k).lstrip("@").lower(): v for k, v in (spec.get("fields") or {}).items()}
    params = spec.get("params") or {}
    usable = set(required) | set(optional) | ({"width", "height"} if "size" in required + optional else set())
    for marker, field in fields.items():
        if marker not in MARKER_INPUTS:
            warnings.append(f"@{marker} is not a ComfyArt marker and is ignored.")
        elif marker not in usable:
            warnings.append(f"@{marker} is not used by this feature and is ignored.")
        elif field not in props:
            errors.append(f"@{marker} is mapped to {field!r}, which {model} does not accept.")
            codes.append({"code": "badField", "model": model, "marker": "@" + marker, "field": str(field)})
    for k in params:
        if k not in props:
            errors.append(f"param {k!r} is not accepted by {model}.")
            codes.append({"code": "badParam", "model": model, "param": str(k)})
    auto = {"image": "image" in props or "images" in props, "image2": "images" in props, "mask": "mask_image" in props,
            "last": "last_image" in props, "audio": "audio" in props, "video": "video" in props,
            "prompt": bool({"prompt", "tags", "style", "text"} & set(props)), "lyrics": "lyrics" in props,
            "size": bool({"size", "aspect_ratio", "resolution"} & set(props)), "count": "num_layers" in props or "prompt" in props,
            "seconds": "duration" in props or "music_length_ms" in props}
    missing = [m for m in required if m not in fields and not auto.get(m) and not (m == "size" and "width" in fields and "height" in fields)]
    if missing:
        errors.append(f"{model} has no field for {', '.join('@' + m for m in missing)}; map it under fields.")
        codes.append({"code": "missingFields", "model": model, "markers": ["@" + m for m in missing]})
    covered = AUTO_FIELDS | set(fields.values()) | set(params)
    unfilled = [k for k in schema.get("required") or [] if k not in covered]
    if unfilled:
        errors.append(f"{model} requires {', '.join(unfilled)}; set it under params or map a marker to it.")
        codes.append({"code": "requiredParams", "model": model, "params": unfilled})
    return {"ok": not errors, "errors": errors, "warnings": warnings, "fields": fields, "codes": codes, "price": base_price_of(model, meta.get(model))}


def _custom_values(inputs: dict) -> dict:
    images = list(inputs.get("images") or [])
    values = {"image": inputs.get("image"), "image2": inputs.get("image2") or (images[0] if images else None), "base": inputs.get("base"),
              "mask": inputs.get("mask"), "last": inputs.get("last_image"), "audio": inputs.get("audio"), "video": inputs.get("video"),
              "prompt": inputs.get("prompt") or inputs.get("text"), "lyrics": inputs.get("lyrics"), "width": inputs.get("width"),
              "height": inputs.get("height"), "count": inputs.get("layers"), "seconds": inputs.get("duration"),
              "strength": inputs.get("strength")}
    if inputs.get("width") and inputs.get("height"):
        values["size"] = f"{int(inputs['width'])}*{int(inputs['height'])}"
    return values


async def _custom_fields(session: aiohttp.ClientSession, inputs: dict, payload: dict) -> None:
    values = _custom_values(inputs)
    for marker, field in (inputs.get("fields") or {}).items():
        marker = str(marker).lstrip("@").lower()
        value = values.get(marker)
        if value in (None, ""):
            continue
        if marker == "mask":
            path = _local_path(str(value))
            if not path:
                raise WaveSpeedError("mask file not found", 400)
            payload[field] = await _upload(session, path, mask_to_white(_read(path)), f"mask-{uuid.uuid4().hex[:8]}.png")
        elif marker in MEDIA_MARKERS:
            payload[field] = await _media(session, str(value))
        else:
            payload[field] = value


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _write(path: str, data: bytes) -> None:
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _local_path(value: str) -> str | None:
    m = ANNOTATED.match(value)
    if m:
        root = os.path.abspath(folder_paths.get_directory_by_type(m.group(2)))
        path = os.path.abspath(os.path.join(root, m.group(1)))
        return path if os.path.commonpath([root, path]) == root else None
    if value.startswith(("/api/view?", "/view?")):
        from ._common import view_path
        return view_path(value)
    return None


def _upload_snapshot(path: str) -> tuple[bytes, bytes]:
    # Editors may replace a reference without changing size or timestamp.
    # Hash the bytes we will send, never a separate read of the same path.
    data = _read(path)
    return data, hashlib.sha256(data).digest()


async def _upload(session: aiohttp.ClientSession, path: str, data: bytes | None = None, name: str | None = None,
                  *, expected: tuple[str, bytes] | None = None) -> str:
    if data is None:
        try:
            data, digest = await asyncio.to_thread(_upload_snapshot, path)
        except OSError as exc:
            raise WaveSpeedError("Cannot read the media file. Reattach it", 400) from exc
        if expected and digest != expected[1]:
            raise WaveSpeedError(f"{expected[0]} changed. Reattach the reference", 400)
        cache = (path, digest, len(data))
        if cache in _uploaded:
            return _uploaded[cache]
    else:
        cache = None
    name = name or os.path.basename(path)
    form = aiohttp.FormData()
    form.add_field("file", data, filename=name, content_type=mimetypes.guess_type(name)[0] or "application/octet-stream")
    async with session.post(f"{_base()}/api/v3/media/upload/binary", data=form) as res:
        body = await _json(res)
        if res.status >= 400:
            raise _status_error(res.status, body)
    url = ((body or {}).get("data") or {}).get("download_url")
    if not url:
        raise WaveSpeedError(f"WaveSpeed upload of {name} returned no URL")
    if cache:
        _uploaded[cache] = url
    return url


async def _image_size(value: str) -> tuple[int, int] | None:
    """Pixel size of a source image, or None when it can't be read."""
    from PIL import Image

    try:
        if value.startswith("data:"):
            import base64
            data = base64.b64decode(value.split(",", 1)[1])
        else:
            data = await _source_bytes(value)
        with Image.open(io.BytesIO(data)) as img:
            return img.size
    except Exception:  # noqa: BLE001 - unreadable source: the caller falls back to the pre-submit error
        return None


async def seg_prompts(inputs: dict) -> dict:
    """#120: sam3-image needs at least one of prompt / box_prompts / point_prompts. Use the user's boxes or
    points when given; else the object description (or this generation's prompt) as text; else one
    full-image box. With none of those the job fails here, before submit, so nothing is charged."""
    params = dict(inputs.get("params") or {})
    if params.get("box_prompts") or params.get("point_prompts"):
        return inputs
    text = str(inputs.get("prompt") or inputs.get("object") or "").strip()
    if text:
        return {**inputs, "prompt": text}
    size = await _image_size(str(inputs.get("image") or "")) if inputs.get("image") else None
    if not size:
        raise WaveSpeedError(SEG_TARGET_MISSING, 400)
    params["box_prompts"] = [{"x_min": 0, "y_min": 0, "x_max": int(size[0]), "y_max": int(size[1])}]
    return {**inputs, "params": params}


def _media_path(value: str, field: str = "") -> str | None:
    if value.startswith(("http://", "https://", "data:")):
        return None
    try:
        path = _local_path(value)
    except ValueError:
        path = None
    if not path or not os.path.isfile(path):
        raise WaveSpeedError(f"input file not found: {field or value}", 400)
    return path


async def _media(session: aiohttp.ClientSession, value: str, *, references=None) -> str:
    expected = references.get(value) if references else None
    path = _media_path(value, expected[0] if expected else "")
    if expected:
        return await _upload(session, path, expected=expected)
    return await _upload(session, path) if path else value


def mask_to_white(data: bytes) -> bytes:
    """ComfyArt masks are white with the target area cut out (transparent); WaveSpeed wants white = target on black."""
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("RGBA")
    alpha = img.getchannel("A")
    out = alpha.point(lambda a: 255 - a).convert("L")
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


def _nearest(options: list[str], aspect: float) -> str:
    def ratio(s: str) -> float:
        a, b = s.split(":")
        return float(a) / float(b)
    return min(options, key=lambda o: abs(math.log(ratio(o) / aspect)))


def _resolution(options: list[str], long_side: int) -> str:
    def px(s: str) -> float:
        return float(s.lower().rstrip("kp")) * (1024 if s.lower().endswith("k") else 1)
    fits = [o for o in options if px(o) >= long_side * 0.9]
    return min(fits, key=px) if fits else max(options, key=px)


def canvas_pixels(inputs: dict) -> tuple[int, int] | None:
    """Pixel width and height from `width`+`height` only — same as build_payload on main.

    A size string such as 1536*2048 is not parsed; WaveSpeed then runs its schema default (1k).
    """
    w, h = inputs.get("width"), inputs.get("height")
    if not (w and h):
        return None
    try:
        w, h = int(w), int(h)
    except (TypeError, ValueError):
        return None
    return (w, h) if w and h else None


def resolution_from_inputs(inputs: dict, enum, default=None) -> str | None:
    """The resolution build_payload will submit, and the one the quote must use.

    Reproduces main (88cbd358) submit behavior: an explicit `resolution` is snapped
    with `_pick` and wins (#708). Otherwise the long edge of width/height is snapped
    with `_resolution`. A size string is not used. None when neither applies
    (caller may apply the schema default — the payload omits the key, WaveSpeed runs 1k).
    """
    options = [str(v) for v in (enum or [])]
    if not options:
        return None
    asked = inputs.get("resolution")
    if asked is not None and str(asked) != "":
        return _pick(options, asked, default)
    pixels = canvas_pixels(inputs)
    if pixels:
        return _resolution(options, max(pixels))
    return None


MEDIA_FIELDS = ("video", "audio", "last_image")
MEDIA_LISTS = ("reference_images", "reference_videos", "reference_audios")


def _snapshot_lists(inputs: dict) -> dict:
    # A caller can reuse or reorder its own arrays while this request awaits I/O.
    return {**inputs, **{k: list(inputs[k]) for k in MEDIA_LISTS if isinstance(inputs.get(k), list)}}


def _reference_digests(inputs: dict) -> dict[str, tuple[str, bytes]]:
    """Pin ordered local inputs for one request, without retaining another copy of each video."""
    pins = {}
    for key in MEDIA_LISTS:
        for index, value in enumerate(inputs.get(key) or []):
            if value in pins:
                continue
            field = f"{key}[{index}]"
            path = _media_path(value, field)
            if not path:
                continue
            digest = hashlib.sha256()
            try:
                with open(path, "rb") as stream:
                    for chunk in iter(lambda: stream.read(256 * 1024), b""):
                        digest.update(chunk)
            except OSError as exc:
                raise WaveSpeedError(f"Cannot read {field}. Reattach the reference", 400) from exc
            pins[value] = (field, digest.digest())
    return pins


def _reference_inputs(props: dict, inputs: dict, *, check_files: bool = False) -> dict:
    """Check the entire set before the first upload. Never truncate a numbered prompt reference."""
    if not any(inputs.get(k) is not None for k in MEDIA_LISTS):
        return inputs
    result = dict(inputs)
    aliases = {"reference_images": "images", "reference_videos": "video"}
    fields = (inputs.get("fields") or {}).values() if inputs.get("custom") else ()
    for key in MEDIA_LISTS:
        values = inputs.get(key)
        if values is None or values == []:
            continue
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise WaveSpeedError(f"{key} requires a list of non-empty media references", 400)
        target = key
        # Some reference-to-video schemas expose an ordered images array and one video.
        # Never reinterpret an ordinary frame, custom mapping or a different feature this way.
        if key not in props and inputs.get("feature") == "reference_to_video" and not inputs.get("custom"):
            target = aliases.get(key, key)
        spec = props.get(target)
        single = target == "video"
        expected = "string" if single else "array"
        if not isinstance(spec, dict) or spec.get("type", expected) != expected:
            raise WaveSpeedError(f"this model does not support {key}; choose a compatible reference model", 400)
        limit = 1 if single else spec.get("maxItems")
        if limit is not None and (type(limit) is not int or len(values) > limit):
            raise WaveSpeedError(f"{key} accepts up to {limit} references, got {len(values)}", 400)
        if ((inputs.get("params") or {}).get(target) is not None or target in fields
                or (target != key and inputs.get(target)) or (target == "images" and inputs.get("image"))):
            raise WaveSpeedError(f"{key} conflicts with another input for {target}", 400)
        if check_files:
            # Estimate requests use placeholders. On execution, check every
            # local input before allowing an earlier reference to upload.
            for index, value in enumerate(values):
                _media_path(value, f"{key}[{index}]")
        if target != key:
            result.pop(key)
            result[target] = values[0] if single else values
    return result


def reference_quote(args: dict, models: dict | None = None) -> tuple[str, dict]:
    """The refs card uses the feature default. Only counts, never media IDs, enter the price request."""
    model = resolve_model("reference_to_video", None)
    meta = (models if models is not None else cached_models()).get(model)
    if not meta:
        return model, {}  # Cold catalog. Estimate and submit will both validate the fetched schema.
    placeholders = {k: ["ref"] * len(args[k]) for k in MEDIA_LISTS if args.get(k)}
    mapped = _reference_inputs(_schema(meta).get("properties") or {}, {"feature": "reference_to_video", **placeholders})
    return model, {"images": mapped["images"]} if "images" in mapped else {}


def _validate_last_image(schema: dict, inputs: dict) -> str | None:
    """An explicit end frame must survive schema filtering and custom overrides."""
    if not inputs.get("last_image"):
        return
    mappings = (inputs.get("fields") or {}) if inputs.get("custom") else {}
    fields = {}
    for key, field in mappings.items():
        marker = str(key).lstrip("@").lower()
        if marker in fields and fields[marker] != field:
            raise WaveSpeedError("ambiguous field mapping for first frame or last_image request", 400)
        fields[marker] = field
    props = schema.get("properties") or {}
    target = fields.get("last", "last_image")
    if not isinstance(target, str) or target not in props:
        raise WaveSpeedError("this model has no field for the requested last_image", 400)
    # Both the native and custom adapters write the closing URL as a scalar.
    end_spec = props[target]
    end_type = end_spec.get("type") if isinstance(end_spec, dict) else None
    if end_type is not None and "string" not in (end_type if isinstance(end_type, list) else [end_type]):
        raise WaveSpeedError("the requested last_image field cannot accept an image URL", 400)
    if (target in ("image", "images", "prompt") or (inputs.get("params") or {}).get(target) is not None
            or (target == "seed" and inputs.get("seed") is not None)
            or (target == "negative_prompt" and str(inputs.get("negative_prompt") or "").strip())
            or any(k != "last" and v == target for k, v in fields.items())):
        raise WaveSpeedError("the last_image field conflicts with another input", 400)
    if not inputs.get("image"):
        # A last frame is not a substitute for a required first frame. Allow
        # endpoints with an optional start, including custom field mappings.
        params = inputs.get("params") or {}
        values = _custom_values(inputs) if fields else {}
        for field in schema.get("required") or []:
            if field not in ("image", "images", fields.get("image")) or params.get(field) is not None:
                continue
            if field in ("image", "images") and any(inputs.get("images") or []):
                continue
            if any(v == field and values.get(k) not in (None, "") for k, v in fields.items()):
                continue
            raise WaveSpeedError("this model requires a first frame in addition to last_image", 400)
        return target

    # A paired request must retain its opening frame too. build_payload prefers
    # images[0], while an explicit @image mapping writes a scalar URL.
    array = "image" not in fields and "images" in props
    first = fields.get("image", "images" if array else "image")
    spec = props.get(first) if isinstance(first, str) else None
    expected = "array" if array else "string"
    kind = spec.get("type") if isinstance(spec, dict) else None
    types = kind if isinstance(kind, list) else [kind]
    if not isinstance(spec, dict) or (kind is not None and expected not in types):
        raise WaveSpeedError("this model has no compatible field for the first frame", 400)
    if (first in ("prompt", "last_image", target) or (inputs.get("params") or {}).get(first) is not None
            or (first == "seed" and inputs.get("seed") is not None)
            or (first == "negative_prompt" and str(inputs.get("negative_prompt") or "").strip())):
        raise WaveSpeedError("the first frame field conflicts with another input", 400)
    if fields:
        values = _custom_values(inputs)
        if any(k != "image" and v == first and values.get(k) not in (None, "") for k, v in fields.items()):
            raise WaveSpeedError("the first frame field conflicts with another input", 400)
    return target


async def _media_fields(session: aiohttp.ClientSession, props: dict, inputs: dict, payload: dict, media) -> None:
    for k in MEDIA_FIELDS:
        if inputs.get(k) and k in props:
            payload[k] = await media(session, str(inputs[k]))
    for k in MEDIA_LISTS:
        if inputs.get(k) and k in props:
            payload[k] = [await media(session, v) for v in inputs[k]]


def _unit(v) -> str:
    """Trailing unit of an enum-style value: '480p' -> 'p', '4k' -> 'k', '1K' -> 'k', 5 -> ''."""
    return re.sub(r"[0-9.\s]", "", str(v)).lower()


def _pick(options: list, value, default=None):
    """Exact enum match (case-insensitive), else the numerically nearest option when the value has the enum's unit, else
    the schema default (when it is one of the options), else the first.
    #159: an image tier like '1K' is never matched by number against video tiers (it used to land on '4k')."""
    first = default if default in options else options[0]
    for o in options:
        if str(o).lower() == str(value).lower():
            return o
    digits = re.sub(r"[^0-9.]", "", str(value))
    if not digits:
        return first
    unit = _unit(value)
    if unit != _unit(options[0]):
        return first  # #159: '1K' against 480p/720p/1080p/4k is not a number to round: the model's default tier
    try:
        num = float(digits)
        nums = [(abs(float(re.sub(r"[^0-9.]", "", str(o)) or "inf") - num), o) for o in options if _unit(o) == unit]
        if nums:
            best = min(nums, key=lambda t: t[0])
            if best[0] != float("inf"):
                return best[1]
    except ValueError:
        pass
    return first


def fit_duration(options: list, seconds):
    """#128: the shortest allowed duration not below the requested seconds, else the longest (3 -> 5, 7 -> 10, 20 -> 15)."""
    try:
        want = float(seconds)
        nums = sorted((float(o), o) for o in options)
    except (TypeError, ValueError):
        return _pick(options, seconds)
    return next((o for n, o in nums if n >= want), nums[-1][1])


def _clamp(spec: dict, value):
    """Keep a free numeric value inside the schema's minimum/maximum (e.g. ace-step-1.5 takes 5..240 s)."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return value
    if spec.get("minimum") is not None:
        num = max(num, float(spec["minimum"]))
    if spec.get("maximum") is not None:
        num = min(num, float(spec["maximum"]))
    return int(num) if spec.get("type") == "integer" or num.is_integer() else num


VOICE_SAMPLE_MISSING = "Please upload a voice sample first"
# #120: wavespeed-ai/sam3-image rejects a job with no prompt, box or point; caught before submit (no charge)
SEG_TARGET_MISSING = "Select or describe the object to segment first"
SAM3_MODEL = "wavespeed-ai/sam3-image"


def default_voice(spec: dict) -> str | None:
    """First preset voice a free-text voice field lists: schema default, else x-suggestions, else the
    'system voice IDs: A, B, ...' list in its description."""
    if spec.get("default"):
        return str(spec["default"])
    sugg = spec.get("x-suggestions") or []
    if sugg:
        return str(sugg[0])
    m = re.search(r"voice IDs?:\s*([A-Za-z0-9_\-]+)", str(spec.get("description") or spec.get("x-hint") or ""))
    return m.group(1) if m else None


def needs_voice_sample(model: str, feature: str, schema: dict, inputs: dict) -> bool:
    """Voice-clone models need an uploaded sample; say so before any quote/confirm/charge."""
    cloning = feature == "voice_clone" or "voice-clone" in model
    return cloning and "audio" in (schema.get("required") or []) and not inputs.get("audio")


def _submitted_seconds(spec: dict, seconds):
    """Normalize the catalog duration identically for the estimate and the wire."""
    if spec.get("enum"):
        return fit_duration(spec["enum"], seconds)
    value = _clamp(spec, seconds)
    bounds = duration_range({"duration": spec})
    if bounds and isinstance(value, (int, float)) and bounds["step"] > 1:
        lo, hi, step = bounds["min"], bounds["max"], bounds["step"]
        if hi >= lo:
            return lo + min(math.ceil((value - lo) / step), math.floor((hi - lo) / step)) * step
    return value


def _av_fields(props: dict, required: set, inputs: dict, payload: dict) -> None:
    """Video/audio knobs: duration, resolution, text, voice, language, lyrics."""
    seconds = inputs.get("duration")
    if seconds:
        if "duration" in props:
            payload["duration"] = _submitted_seconds(props["duration"], seconds)
        elif "music_length_ms" in props:
            payload["music_length_ms"] = int(float(_clamp(props["music_length_ms"], float(seconds) * 1000)))
    if inputs.get("resolution") and props.get("resolution", {}).get("enum"):
        payload["resolution"] = _pick(props["resolution"]["enum"], inputs["resolution"], props["resolution"].get("default"))
    if inputs.get("text") and "text" in props:
        payload["text"] = str(inputs["text"])
    if "lyrics" in props and (inputs.get("lyrics") or "lyrics" in required):
        payload["lyrics"] = str(inputs.get("lyrics") or "[instrumental]")
    voice = inputs.get("voice")
    for k in ("voice", "voice_id"):
        if k in props:
            enum = props[k].get("enum")
            if enum:
                payload[k] = _pick(enum, voice) if voice else enum[0]
            elif voice:
                payload[k] = str(voice)
            elif k in required and (preset := default_voice(props[k])):
                payload[k] = preset  # free-text voice ids (speech-2.8-turbo, eleven-v4): first listed preset
    if "custom_voice_id" in required and "custom_voice_id" not in payload and payload.get("audio"):
        # minimax/voice-clone names the new voice: >= 8 chars, starts with a letter, letters + digits
        payload["custom_voice_id"] = f"ComfyArt{uuid.uuid4().hex[:8]}"
    model_spec = props.get("model") or {}
    if "model" in required and model_spec.get("enum") and "model" not in payload:
        payload["model"] = model_spec.get("default") or model_spec["enum"][0]
    lang = props.get("language", {}).get("enum")
    if lang and "text" in payload:
        payload["language"] = "auto" if "auto" in lang else lang[0]


# Live WaveSpeed marks `size` x-hidden on some edit models, including
# wavespeed-ai/qwen-image-2.0/edit. build_payload used to skip that hidden
# size field, so #828 exact-size skills refused to submit when a reference
# image was attached. Only these two ids may send the hidden `size` field;
# every other hidden field on every model is still dropped.
HIDDEN_SIZE_ALLOWLIST = frozenset({
    "wavespeed-ai/qwen-image-2.0/edit",
    "wavespeed-ai/qwen-image-2.0/text-to-image",
})


def submits_size_field(spec: dict | None, model: str = "") -> bool:
    """True when build_payload / provider_submit should include schema `size`."""
    if not isinstance(spec, dict):
        return False
    if spec.get("x-hidden") and str(model) not in HIDDEN_SIZE_ALLOWLIST:
        return False
    return True


def _size_value(spec: dict, w: int, h: int) -> str:
    """size as the schema wants it: free W*H, or the closest enum entry (ratios like 16:9 or sizes like 1024*1536)."""
    enum = [str(v) for v in spec.get("enum") or []]
    if not enum:
        return f"{w}*{h}"
    def shape(v: str):
        for sep in (":", "*", "x"):
            if sep in v:
                a, b = v.split(sep, 1)
                try:
                    return float(a), float(b)
                except ValueError:
                    return None
        return None
    parsed = [(v, shape(v)) for v in enum]
    good = [(v, d) for v, d in parsed if d and d[1]]
    if not good:
        return enum[0]
    ratio = w / h
    return min(good, key=lambda vd: (abs(math.log((vd[1][0] / vd[1][1]) / ratio)), abs(vd[1][0] * vd[1][1] - w * h) if ":" not in vd[0] else 0))[0]


# ACE-Step's tempo / lyrics language / key (agent generate_music, upstream v1.0.1). The frontend only
# sends them for ACE-Step; a schema without dedicated fields gets them appended to the style tags.
MUSIC_FIELDS = {"bpm": ("bpm",), "language": ("language", "vocal_language"), "key": ("keyscale", "key_scale", "key")}


def _ace_music_fields(props: dict, music, payload: dict) -> None:
    if not isinstance(music, dict):
        return
    extra = []
    for name, fields in MUSIC_FIELDS.items():
        value = music.get(name)
        if value in (None, ""):
            continue
        field = next((f for f in fields if f in props), None)
        if field:
            payload[field] = int(value) if name == "bpm" else str(value)
        else:
            extra.append(f"{int(value)} bpm" if name == "bpm" else f"{'key' if name == 'key' else 'language'} {value}")
    if extra:
        payload["tags"] = ", ".join([payload["tags"], *extra])


# #202 LoRA: the user pastes a HuggingFace or Civitai URL plus a weight (0-200 %, scale = weight / 100); it is sent in the
# model's `loras` field ([{path, scale}], WaveSpeed schema) and priced with it. A model without `loras` never drops them.
_LORA_HF = re.compile(r"^https://(?:huggingface\.co|hf\.co)/[\w.-]+/[\w.-]+/(?:resolve|blob)/[^\s?#]+\.safetensors(?:\?[^\s#]*)?$")
_LORA_CIVITAI = re.compile(r"^https://civitai\.com/(?:api/download/models/\d+(?:\?[^\s#]*)?|models/\d+(?:/[\w.-]*)?\?(?:[^\s#]*&)?modelVersionId=(\d+)[^\s#]*)$")


def lora_url(url) -> str | None:
    """The downloadable LoRA URL for a HuggingFace/Civitai link, or None when it is not one (#202)."""
    u = str(url or "").strip()
    if _LORA_HF.match(u):
        return u.replace("/blob/", "/resolve/", 1)
    m = _LORA_CIVITAI.match(u)
    if m:
        return f"https://civitai.com/api/download/models/{m.group(1)}" if m.group(1) else u
    return None


def lora_payload(props: dict, inputs: dict) -> list[dict]:
    """`loras` as submitted and priced: [{path, scale}], or [] when the job has none. Raises (kind loraUrl /
    loraUnsupported) for a bad URL or a model whose schema has no `loras`, so they are never silently ignored."""
    picks = [p for p in (inputs.get("loras") or []) if isinstance(p, dict)]
    if not picks:
        return []
    if "loras" not in props:
        raise WaveSpeedError("this model does not support LoRA", 400, kind="loraUnsupported")
    out = []
    for p in picks:
        path = lora_url(p.get("name") or p.get("path"))
        if not path:
            raise WaveSpeedError("LoRA URL must be a HuggingFace LoRA file link or a Civitai download link", 400, kind="loraUrl")
        w = p.get("strength")
        scale = float(w) / 100 if isinstance(w, (int, float)) and not isinstance(w, bool) else float(p.get("scale", 1))
        out.append({"path": path, "scale": round(min(max(scale, 0.0), 4.0), 2)})
    limit = (props.get("loras") or {}).get("maxItems")
    if isinstance(limit, int) and limit > 0 and len(out) > limit:
        raise WaveSpeedError(f"this model takes at most {limit} LoRAs", 400, kind="loraTooMany")
    return out


def validate_user_ratio(schema: dict, inputs: dict, model: str = "", payload: dict | None = None) -> None:
    """#994: validate against the model that will actually run, not the skill
    whitelist or a guessed Auto model. Check schema before media/quote, and
    validate the final mapped payload before provider POST. Unmarked legacy/
    default requests keep their existing snapping behavior."""
    asked = str(inputs.get("user_ratio") or "")
    if not asked:
        return
    from fractions import Fraction
    def fraction(value):
        try:
            a, b = str(value).replace("*", ":").replace("x", ":").split(":")
            a, b = Fraction(a), Fraction(b)
            return a / b if a > 0 and b > 0 else None
        except (ValueError, ZeroDivisionError):
            return None
    target = fraction(asked)
    props = schema.get("properties") or {}
    ratios = (props.get("aspect_ratio") or {}).get("enum") or []
    options = ", ".join(map(str, ratios)) or "explicit width*height / 明确像素尺寸"
    def refuse(reason):
        raise WaveSpeedError(
            f"请求比例 {asked} 无法由当前模型 {model} 保证：{reason}。请选择 {options}；未提交。"
            f" / Requested ratio {asked} cannot be preserved by {model}: {reason}. "
            f"Choose {options}; nothing submitted.", 400, kind="userRatioUnsupported")
    if target is None:
        refuse("invalid ratio")
    if ratios:
        if not any(fraction(r) == target for r in ratios):
            refuse("unsupported aspect_ratio")
    elif not ("size" in props and submits_size_field(props["size"], model)):
        refuse("schema has no supported ratio or pixel-size field")
    pixels = canvas_pixels(inputs)
    if not pixels or abs(Fraction(pixels[0], pixels[1]) / target - 1) > Fraction(1, 100):
        refuse("requested pixels conflict with user ratio")
    if payload is not None:
        # params/custom fields and enum size snapping run AFTER ordinary mapping.
        # Validate the final payload too, so none can silently override intent.
        sent = payload.get("aspect_ratio") if ratios else payload.get("size")
        actual = fraction(sent)
        if actual is None or (actual != target if ratios else abs(actual / target - 1) > Fraction(1, 100)):
            refuse("final payload would override user ratio")


def _read_loop_frame(path: str) -> tuple[bytes, bytes]:
    if not os.path.isfile(path):
        raise WaveSpeedError("Loop frame unavailable. Reattach the image", 400)
    try:
        data, digest = _upload_snapshot(path)
    except OSError as exc:
        raise WaveSpeedError("Cannot read the loop frame. Reattach the image", 400) from exc
    if not data:
        raise WaveSpeedError("Empty loop frame. Reattach the image", 400)
    return data, digest


async def _bind_loop_frame(session: aiohttp.ClientSession, inputs: dict) -> dict:
    """Resolve one placed still once, before any upload can yield to a file replacement."""
    first, last = inputs.get("image"), inputs.get("last_image")
    if not first or not last:
        return inputs
    try:
        path = _local_path(first)
        if not path or path != _local_path(last):
            return inputs
    except ValueError as exc:
        raise WaveSpeedError("Frame unavailable. Reattach the image", 400) from exc
    data, digest = await asyncio.to_thread(_read_loop_frame, path)
    key = (path, digest, len(data))
    url = _uploaded.get(key)
    if not url:
        url = await _upload(session, path, data)
        _uploaded[key] = url
    return {**inputs, "image": url, "last_image": url}


_VIDEO_SOUND_FIELDS = ("generate_audio", "sound", "keep_original_sound")


def _video_sound(props: dict, inputs: dict, defaults: dict) -> dict:
    """Map the video card's audio switch to supported booleans for both quote and submit."""
    if feature_kind(str(inputs.get("feature") or "")) != "video":
        return {}
    params = inputs.get("params") or {}
    audio = params.get("generate_audio")
    result = {}
    for key in _VIDEO_SOUND_FIELDS:
        spec = props.get(key)
        if not isinstance(spec, dict) or spec.get("type", "boolean") != "boolean":
            continue
        value = params.get(key)
        if value is None:
            # Explicit provider fields win. Muting must also disable source passthrough.
            if key == "sound" and isinstance(audio, bool) and (not audio or "generate_audio" not in props):
                value = audio
            elif key == "keep_original_sound" and audio is False:
                value = False
            else:
                value = defaults.get(key)
        if isinstance(value, bool):
            result[key] = value
    return result


async def build_payload(session: aiohttp.ClientSession, schema: dict, inputs: dict, model: str = "",
                        *, references=None) -> dict:
    """Map ComfyArt's logical inputs onto whatever fields this model's schema accepts."""
    validate_user_ratio(schema, inputs, model)
    props = schema.get("properties") or {}
    source = _snapshot_lists(inputs)
    inputs = _reference_inputs(props, source, check_files=True)
    if references is None and any(source.get(k) for k in MEDIA_LISTS):
        references = await asyncio.to_thread(_reference_digests, source)
    media = partial(_media, references=references) if references else _media
    closing_field = _validate_last_image(schema, inputs)
    inputs = await _bind_loop_frame(session, inputs)
    payload: dict = {}
    images = [v for v in ([inputs.get("image")] if inputs.get("image") else []) + list(inputs.get("images") or []) if v]
    if images:
        urls = [await media(session, v) for v in images]
        if "images" in props:
            limit = props["images"].get("maxItems")
            payload["images"] = urls[:limit] if limit else urls
        elif "image" in props:
            payload["image"] = urls[0]
    if inputs.get("mask") and ("mask_image" in props):
        path = _local_path(inputs["mask"])
        if not path:
            raise WaveSpeedError("mask file not found", 400)
        payload["mask_image"] = await _upload(session, path, mask_to_white(_read(path)), f"mask-{uuid.uuid4().hex[:8]}.png")
    pixels = canvas_pixels(inputs)
    if pixels:
        w, h = pixels
        if "size" in props and submits_size_field(props.get("size"), model):
            payload["size"] = _size_value(props["size"], int(w), int(h))
        if props.get("aspect_ratio", {}).get("enum"):
            payload["aspect_ratio"] = _nearest(props["aspect_ratio"]["enum"], w / h)
    res_enum = (props.get("resolution") or {}).get("enum")
    tier = resolution_from_inputs(inputs, res_enum)
    if tier:
        payload["resolution"] = tier  # explicit in-enum value wins over the long-edge snap (#708)
    if not pixels and inputs.get("ratio") and props.get("aspect_ratio", {}).get("enum"):
        a, b = str(inputs["ratio"]).split(":")
        payload["aspect_ratio"] = _nearest(props["aspect_ratio"]["enum"], float(a) / float(b))
    await _media_fields(session, props, inputs, payload, media)
    _av_fields(props, set(schema.get("required") or []), inputs, payload)
    if inputs.get("custom"):
        await _custom_fields(session, inputs, payload)
    closing_url = payload.get(closing_field) if closing_field else None
    for k, v in (inputs.get("params") or {}).items():
        if k in props and v is not None:
            payload[k] = v
    defaults = model_defaults(model)
    for key, value in _video_sound(props, inputs, defaults).items():
        payload.setdefault(key, value)
    for k, v in defaults.items():
        if k in props and k not in payload:
            payload[k] = v
    prompt = str(inputs.get("prompt") or "").strip()
    layers = inputs.get("layers")
    if isinstance(layers, int) and layers > 0:
        if "num_layers" in props:
            payload["num_layers"] = layers
        elif "prompt" in props:
            # models without a layer-count field (seedream) take the user's count in the prompt
            base = prompt.rstrip(" .。")
            prompt = f"{base}{'. ' if base else ''}Separate into {layers} layers."
    if prompt and "prompt" not in props and "tags" in props:
        payload["tags"] = prompt  # ACE-Step names its style prompt "tags"
        _ace_music_fields(props, inputs.get("music"), payload)
    if prompt and "prompt" not in props and "tags" not in props and "style" in props:
        payload["style"] = prompt  # #509: YuE2 names its style prompt "style"
    if prompt and "prompt" in props:
        payload["prompt"] = prompt
    if inputs.get("seed") is not None and "seed" in props:
        payload["seed"] = int(inputs["seed"]) % 2147483647
    negative = str(inputs.get("negative_prompt") or "").strip()
    if negative and "negative_prompt" in props:
        payload["negative_prompt"] = negative  # #201: only models whose schema takes it
    if loras := lora_payload(props, inputs):
        payload["loras"] = loras  # #202
    gif = gif_image.requests_gif(inputs) or str(payload.get("output_format") or "").lower() == "gif"
    if inputs.get("png") and not gif and not svg_image.requests_svg(inputs) and "png" in (props.get("output_format", {}).get("enum") or []):
        payload["output_format"] = "png"
    _finalize_gif(props, payload)
    _finalize_svg(props, payload, inputs)
    missing = [k for k in schema.get("required") or [] if k not in payload]
    if missing:
        raise WaveSpeedError(f"this model needs {', '.join(missing)}", 400)
    validate_user_ratio(schema, inputs, model, payload)
    if closing_field and (not closing_url or payload.get(closing_field) != closing_url):
        raise WaveSpeedError("another parameter would override last_image", 400)
    return payload


def _finalize_svg(props: dict, payload: dict, inputs: dict) -> None:
    """#826: SVG is text-to-image on a schema that lists svg. Edit schemas raise. Quality is not pinned here."""
    if not svg_image.requests_svg(inputs) and str(payload.get("output_format") or "").lower() != "svg":
        return
    blocked = svg_image.block_reason(inputs if svg_image.requests_svg(inputs) else {**inputs, "output_format": "svg"})
    if blocked:
        raise WaveSpeedError(blocked["message"], 400, kind=blocked["kind"])
    enum = (props.get("output_format") or {}).get("enum") or []
    if enum and not svg_image.has_svg({"properties": props}):
        raise WaveSpeedError(svg_image.USER["edit"]["zh"] + " / " + svg_image.USER["edit"]["en"], 400, kind="svgEdit")
    payload["output_format"] = "svg"
    payload.pop("frame_count", None)
    payload.pop("frame_duration_ms", None)
    if "num_images" in props:
        payload["num_images"] = 1


def _finalize_gif(props: dict, payload: dict) -> None:
    """#825: send gif frames only when the schema accepts them, clamped to the documented range.
    A format the schema does not list is dropped (2.5 has no gif). Quality and complexity stay as the caller set them."""
    fmt = payload.get("output_format")
    enum = (props.get("output_format") or {}).get("enum") or []
    if fmt and enum and fmt not in enum:
        payload.pop("output_format", None)
        fmt = None
    if str(fmt or "").lower() != "gif":
        payload.pop("frame_count", None)
        payload.pop("frame_duration_ms", None)
        return
    if "frame_count" in props:
        payload["frame_count"] = gif_image.clamp_int(payload.get("frame_count"), gif_image.FRAME_COUNT)
    else:
        payload.pop("frame_count", None)
    if "frame_duration_ms" in props:
        payload["frame_duration_ms"] = gif_image.clamp_int(payload.get("frame_duration_ms"), gif_image.FRAME_MS)
    else:
        payload.pop("frame_duration_ms", None)


_submits: list[float] = []


def limits() -> dict:
    base = {"wavespeed_concurrent": 300, "wavespeed_submits_per_minute": 500, "app_concurrent": 8, "batch_max": 50, "confirm_usd": 0.5}
    return {**base, **(load_config().get("limits") or {})}


def _check_limits() -> None:
    lim = limits()
    active = min(lim["app_concurrent"], lim["wavespeed_concurrent"])
    if _active() >= active:
        raise WaveSpeedError(f"too many cloud jobs running (max {active}); wait for one to finish", 429)
    now = time.time()
    _submits[:] = [t for t in _submits if now - t < 60]
    if len(_submits) >= lim["wavespeed_submits_per_minute"]:
        raise WaveSpeedError("too many cloud submits this minute; try again shortly", 429)


def _active() -> int:
    return sum(1 for j in _jobs.values() if not j.get("done") and not j.get("_detached"))


def _detach_scene(group: dict) -> None:
    # Only stop local tracking. Keep the provider ID and ledger intact for
    # independent retrieval. A stopped board cannot fetch its last scene.
    if group.get("group"):
        scene = _jobs.get(group["group"][-1])
        if scene and not scene.get("result"):
            scene["_detached"] = True


PREFS_FILE = "wavespeed_prefs.json"
QUOTE_TTL = 300.0
# #968: the price API is a free, read-only call made before any submit. Paid acceptance saw a 10.61 s
# cold-start response against the old 10 s timeout, so the quote now waits 15 s and retries once on a
# transport error/timeout; a 4xx is not retried. Retrying this call can never submit a job twice.
QUOTE_TIMEOUT_S = 15.0
QUOTE_RETRIES = 1
QUOTE_RETRY_BACKOFF_S = 0.3
_quotes: dict[str, tuple[float, float]] = {}
# scalar fields that change a model's price; media and prompts never do
_PRICE_FIELDS = ("duration", "resolution", "aspect_ratio", "ratio", "size", "num_images", "quality", "thinking", "output_format", "frame_count", "frame_duration_ms")


# #397: confirm line is stored as integer UI credits (1 credit = $0.01). Legacy confirm_usd
# prefs migrate via ui_credits without loss. Backend comparison still uses USD (= credits/100).
CONFIRM_CREDITS_MAX = 100_000  # same ceiling as the old $0–$1000 range
DEFAULT_CONFIRM_CREDITS = 50   # was limits()["confirm_usd"] = 0.5


def valid_confirm_usd(v) -> bool:
    """Legacy USD confirm-line validator (migration only)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 1000


def valid_confirm_credits(v) -> bool:
    """Integer credit count in [0, CONFIRM_CREDITS_MAX]. Floats that equal an int are accepted."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return False
    if v < 0 or v > CONFIRM_CREDITS_MAX:
        return False
    return float(v) == int(v)


def migrate_confirm_prefs(data: dict) -> tuple[int, bool]:
    """Return (credits, dirty). dirty=True when a legacy confirm_usd value must be rewritten."""
    from ..bot.run_budget import ui_credits
    if not isinstance(data, dict):
        return DEFAULT_CONFIRM_CREDITS, False
    if "confirm_credits" in data and valid_confirm_credits(data["confirm_credits"]):
        return int(data["confirm_credits"]), False
    if "confirm_usd" in data and valid_confirm_usd(data["confirm_usd"]):
        return ui_credits(float(data["confirm_usd"])), True
    return DEFAULT_CONFIRM_CREDITS, False


def confirm_credits() -> int:
    """User's confirm line in UI credits. Migrates legacy confirm_usd prefs once, without loss."""
    path = app_path(PREFS_FILE)
    try:
        raw = json.loads(open(path).read())
        credits, dirty = migrate_confirm_prefs(raw if isinstance(raw, dict) else {})
        if dirty:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump({"confirm_credits": credits}, f)
        return credits
    except (OSError, ValueError, AttributeError, TypeError):
        return DEFAULT_CONFIRM_CREDITS


def confirm_usd() -> float:
    """USD threshold for backend comparison / estimate payloads. Derived from confirm_credits."""
    return confirm_credits() / 100.0


def needs_confirm(price: float) -> bool:
    """True when `price` meets the confirm threshold (4dp, same as bot/plan_quote). #305"""
    limit = confirm_usd()
    if limit == 0:
        return True
    return round(float(price), 4) >= round(float(limit), 4)


def _price_inputs(inputs: dict, model: str = "") -> dict:
    """Price-relevant fields; a tier picked under params (quality) and #134 model_defaults count too,
    so the confirm price is the one for the tier that will actually run."""
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    merged = {**model_defaults(model), **{k: v for k, v in params.items() if v is not None}, **inputs}
    out = {k: merged[k] for k in _PRICE_FIELDS if isinstance(merged.get(k), (int, float, str)) and k in merged}
    inputs = merged
    if "ratio" in out:
        out["aspect_ratio"] = out.pop("ratio")
    if isinstance(inputs.get("width"), int) and isinstance(inputs.get("height"), int):
        out["size"] = f"{inputs['width']}*{inputs['height']}"
    return out


def _submitted_tier(props: dict, inputs: dict, priced: dict) -> dict:
    """#159: map the priced scalar fields through the schema exactly like build_payload/_av_fields do, so the
    quoted tier is the submitted tier (duration rounded up, resolution/aspect_ratio snapped to the enum)."""
    out = dict(priced)
    if "duration" in out and "duration" in props:
        out["duration"] = _submitted_seconds(props["duration"] or {}, out["duration"])
    merged = {**inputs, **out}
    pixels = canvas_pixels(merged)
    res_enum = (props.get("resolution") or {}).get("enum")
    ar_enum = (props.get("aspect_ratio") or {}).get("enum")
    if res_enum:
        res_default = (props.get("resolution") or {}).get("default")
        tier = resolution_from_inputs(merged, res_enum, res_default)
        if tier:
            out["resolution"] = tier
        elif res_default in res_enum:
            out["resolution"] = res_default  # not sent: WaveSpeed runs its schema default, so that is the tier
    if ar_enum:
        try:
            if pixels:
                out["aspect_ratio"] = _nearest(ar_enum, pixels[0] / pixels[1])
            elif out.get("aspect_ratio") and ":" in str(out["aspect_ratio"]):
                a, b = str(out["aspect_ratio"]).split(":")
                out["aspect_ratio"] = _nearest(ar_enum, float(a) / float(b))
        except (ValueError, ZeroDivisionError):
            pass
    # a field the schema doesn't take is never submitted (build_payload only sends schema properties), so it never
    # prices either. #182: this holds for an empty schema too (model missing from the catalog, or no properties):
    # submit then sends none of these fields, so the quote must not price e.g. a storyboard scene's duration.
    return {k: v for k, v in out.items() if k in props}


def _is_default_tier(props: dict, priced: dict) -> bool:
    """#159 / #425: the catalog base_price is the price of the schema's default tier, so it only estimates a job
    submitted at that tier (resolution, duration, quality, aspect ratio, thinking at their schema default, or the
    first enum value without one). Any other tier has no known price: the dialog then shows no amount (never the
    catalog price of another tier)."""
    for k in ("resolution", "duration", "quality", "aspect_ratio", "thinking", *_VIDEO_SOUND_FIELDS):
        spec = props.get(k) or {}
        if k not in priced or not (spec.get("enum") or "default" in spec):
            continue
        tier = spec["default"] if "default" in spec else spec["enum"][0]
        if str(priced[k]).lower() != str(tier).lower():
            return False
    return True


def _gif_confirm(inputs: dict) -> dict | None:
    """Frame count and duration already written onto this request. Not a second clamp."""
    if not inputs.get("gif_route"):
        return None
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    count, ms = params.get("frame_count"), params.get("frame_duration_ms")
    if not isinstance(count, int) or isinstance(count, bool) or not isinstance(ms, int) or isinstance(ms, bool):
        return None
    out = {"frame_count": count, "frame_duration_ms": ms}
    asked = inputs.get("gif_asked_frame_count")
    asked_ms = inputs.get("gif_asked_frame_duration_ms")
    if isinstance(asked, int) and not isinstance(asked, bool):
        out["asked_frame_count"] = asked
    if isinstance(asked_ms, int) and not isinstance(asked_ms, bool):
        out["asked_frame_duration_ms"] = asked_ms
    return out


def tier_label(priced: dict) -> str:
    """Short tier for the confirm dialog, e.g. '480p · 5s' or '1k · GIF · 9f · 200ms'."""
    parts = [str(priced["resolution"])] if priced.get("resolution") else []
    if priced.get("duration"):
        parts.append(f"{priced['duration']}s")
    fmt = str(priced.get("output_format") or "").lower()
    if fmt == "svg":
        parts.append("SVG")
        parts.append("n=1")
    elif fmt == "gif":
        parts.append("GIF")
        if priced.get("frame_count") not in (None, ""):
            parts.append(f"{priced['frame_count']}f")
        if priced.get("frame_duration_ms") not in (None, ""):
            parts.append(f"{priced['frame_duration_ms']}ms")
    return " · ".join(parts)


# #185: models charged per second of input media although their schema takes no duration (whisper is charged by audio
# length). The caller passes the media length as `duration`; it is used only to price the job (sent to the free price
# API, never in the submit payload, which only carries schema fields). Unknown length: priced at 60 s and labelled.
DURATION_BILLED = {"wavespeed-ai/openai-whisper-turbo"}
DURATION_FALLBACK_S = 60


def media_seconds(inputs: dict) -> int | None:
    """#185: the caller's media length in whole seconds (rounded up), or None when unknown/invalid."""
    d = inputs.get("duration")
    if isinstance(d, (int, float)) and not isinstance(d, bool) and math.isfinite(d) and d > 0:
        return max(1, math.ceil(d))
    return None


def ref_count(props: dict, inputs: dict) -> int:
    """#192: how many reference images build_payload sends in `images` (image + images, capped at maxItems)."""
    if "images" not in props:
        return 0
    images = [v for v in ([inputs.get("image")] if inputs.get("image") else []) + list(inputs.get("images") or []) if v]
    limit = (props.get("images") or {}).get("maxItems")
    return min(len(images), limit) if isinstance(limit, int) and limit > 0 else len(images)


async def priced_inputs(model: str, inputs: dict) -> dict:
    """The price-relevant fields as they will be submitted (#128 duration, #159 resolution/aspect_ratio)."""
    priced = _price_inputs(inputs, model)
    try:
        props = _schema((await catalog()).get(model)).get("properties") or {}
    except (WaveSpeedError, aiohttp.ClientError, asyncio.TimeoutError, AttributeError):
        props = {}
    if props:
        inputs = _reference_inputs(props, inputs)
    out = _submitted_tier(props, inputs, priced)
    out.update(_video_sound(props, inputs, model_defaults(model)))
    if (n := ref_count(props, inputs)) and "images" in props:
        # #192: WaveSpeed prices image edits by the number of reference images (sunburst +$0.015 per extra image; the
        # free price API only counts them, verified with placeholder strings), so quote the count build_payload submits
        out["images"] = [f"ref-{i + 1}" for i in range(n)]
    if inputs.get("mask") and "mask_image" in props:
        # #910: build_payload submits the mask as mask_image, and WaveSpeed prices it like one more input image
        # (2.6 edit: +$0.015, price API 2026-11-12), so the quote carries it too (a placeholder; only presence counts)
        out["mask_image"] = "mask-1"
    if model in DURATION_BILLED and "duration" not in props:
        out["duration"] = media_seconds(inputs) or DURATION_FALLBACK_S  # #185: pricing only
    if props and (loras := lora_payload(props, inputs)):
        out["loras"] = loras  # #202: quoted with the LoRAs it is submitted with, so quote == charge
    return out


def duration_estimated(model: str, inputs: dict) -> bool:
    """#185: a per-second model priced at the 60 s fallback because the media length is unknown."""
    return model in DURATION_BILLED and media_seconds(inputs) is None


class _Quoted(tuple):
    """#968: `(price, source)` — exactly the two elements `_quote` always answered — with the estimate
    `reason` carried beside them. Keeping the pair keeps every existing unpack and `_quote` patch working."""

    def __new__(cls, price: float | None, source: str, reason: str = ""):
        self = super().__new__(cls, (price, source))
        self.reason = reason
        return self


async def quote(model: str, inputs: dict) -> tuple[float | None, str]:
    """The three-state price (#968): (amount, source) with source `quote` | `estimate` | `unpriced`."""
    price, source, _reason = await quote_detail(model, inputs)
    return price, source


async def quote_detail(model: str, inputs: dict) -> tuple[float | None, str, str]:
    """#968: (amount, source, reason); `quote` returns the same contract without the reason.

    `reason` says why a price is not exact so the card can label it, e.g. `list_price` when the fallback
    used WaveSpeed's **undiscounted** published table (an upper bound, never the discount price) and
    `duration_fallback` when a per-second job was priced at the 60 s stand-in.
    """
    answer = await _quote(model, inputs)
    price, source = answer[0], answer[1]
    reason = str(getattr(answer, "reason", "") or "")
    if source == "quote" and duration_estimated(model, inputs):
        source, reason = "estimate", "duration_fallback"
    return price, source, reason


def _official_price_amount(payload: object) -> float | None:
    """USD from one price response, or None when it must not be cached as a quote.

    A missing or unsuccessful business code, a missing or non-object data field, a
    non-numeric amount, a negative amount, or a non-finite amount is not a
    quote. Zero is a real price and is kept. Failure is never rewritten to 0.
    """
    if not isinstance(payload, dict) or payload.get("code") != 200:
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    if "discounted_price" in data:
        price = data.get("discounted_price")
    elif "price" in data:
        price = data.get("price")
    else:
        return None
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        return None
    amount = float(price)
    if not math.isfinite(amount) or amount < 0:
        return None
    return amount


async def _quote(model: str, inputs: dict) -> tuple[float | None, str]:
    """Price of one run via WaveSpeed's free POST /api/v3/model/price, cached 5 minutes, for the tier that will be
    submitted. #159: when the price API fails the catalog base_price is returned as source 'estimate' only if the
    submitted tier is the schema's default tier (the tier base_price is for), labelled 「估算价」/'Estimated'; otherwise
    (None, 'unpriced'): no amount is shown and the job always asks before it is submitted.

    #968: the answer is the usual `(price, source)` pair with `.reason` beside it. `list_price` marks the
    undiscounted published table, which is only an upper bound of the (usually discounted) charge and must not be
    shown as an exact price."""
    priced = await priced_inputs(model, inputs)
    if svg_image.requests_svg(inputs) or str(priced.get("output_format") or "").lower() == "svg":
        # Local still cell + $0.02. Do not call the price API and do not submit.
        quality = str(priced.get("quality") or "medium")
        resolution = str(priced.get("resolution") or "1k")
        stub = svg_image.local_usd(model, quality, resolution)
        if stub is None:
            return _Quoted(None, "unpriced")
        return _Quoted(float(stub), "estimate", "svg_stub")
    # Official POST /api/v3/model/price takes singular `input`. Job payloads and the
    # priced dict stay plural `inputs`; that key is not this request's body. Sending
    # it here is not a price for resolution, quality, or reference count. A missing
    # amount is not turned into 0 and is not cached as a quote.
    body = {"model_id": model, "input": gif_image.billable(priced)}
    ck = json.dumps(body, sort_keys=True)
    # No key: do not call the price API and do not load the catalog. The published
    # table is an estimate; anything else is unpriced, which still asks before submit.
    if not has_key():
        n = len(priced.get("images") or []) + (1 if priced.get("mask_image") else 0)
        stub = gif_image.documented_usd(model, str(priced.get("quality") or "medium"), str(priced.get("resolution") or "1k"), n)
        if stub is not None:
            return _Quoted(float(stub), "estimate", "list_price")
        return _Quoted(None, "unpriced")
    hit = _quotes.get(ck)
    if hit and time.time() - hit[1] < QUOTE_TTL:
        return _Quoted(hit[0], "quote", "cache")
    # #968: cold starts can take longer than the old 10 s (paid acceptance 2026-11-13 hit 10.61 s). The
    # free price call is read-only and is never the submit, so one short retry cannot double-charge a job;
    # a 4xx is not retried (the same request will fail the same way).
    for attempt in range(QUOTE_RETRIES + 1):
        try:
            async with aiohttp.ClientSession(headers=_headers()) as session:
                async with session.post(f"{_base()}/api/v3/model/price", json=body,
                                        timeout=aiohttp.ClientTimeout(total=QUOTE_TIMEOUT_S)) as res:
                    if res.status != 200:
                        if res.status >= 500 and attempt < QUOTE_RETRIES:
                            # #968: a 5xx can be transient (cold start / upstream blip): retry once.
                            log.warning("WaveSpeed price API %s for %s (attempt %d); retrying once",
                                        res.status, model, attempt + 1)
                            await asyncio.sleep(QUOTE_RETRY_BACKOFF_S)
                            continue
                        log.warning("WaveSpeed price API %s for %s %s; showing an estimate", res.status, model, priced)
                        break
                    payload = await _json(res)
            amount = _official_price_amount(payload)
            if amount is None:
                break
            _quotes[ck] = (amount, time.time())
            return _Quoted(amount, "quote", "live")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            if attempt >= QUOTE_RETRIES:
                log.warning("WaveSpeed price API %s for %s after %d attempt(s); showing an estimate",
                            type(e).__name__, model, attempt + 1)
                break
            log.warning("WaveSpeed price API %s for %s (attempt %d); retrying once", type(e).__name__, model, attempt + 1)
            await asyncio.sleep(QUOTE_RETRY_BACKOFF_S)
    # Published GPT Image 2.6 / 2.5 table when the price API is down. GIF uses the still cell; frames are
    # not a multiplier. Unset quality/resolution are the schema defaults (medium / 1k), which #189 also
    # leaves unpinned. #910: an edit adds $0.015 per input image (images + mask_image), not the catalog's
    # one-image base_price. documented_usd returns None for models with no lock table.
    # #968: the published table is the list price, not the discounted price the price API charges; the card
    # labels it 「标价上限估算」 (reason list_price) instead of passing it off as the exact quote.
    n = len(priced.get("images") or []) + (1 if priced.get("mask_image") else 0)
    stub = gif_image.documented_usd(model, str(priced.get("quality") or "medium"), str(priced.get("resolution") or "1k"), n)
    if stub is not None:
        return _Quoted(float(stub), "estimate", "list_price")
    meta = (await catalog()).get(model) or {}
    base = base_price_of(model, meta)
    if model in DURATION_BILLED and isinstance(base, (int, float)) and not isinstance(base, bool) and priced.get("duration"):
        # #185: the catalog base_price of a per-second model is its price per second of media (whisper $0.0007/s,
        # WaveSpeed docs; a real 4.752 s clip was charged $0.0035 = 5 s x $0.0007), so the local estimate is
        # base_price x rounded-up seconds (60 s when the length is unknown), labelled 「估算价」, never unpriced.
        return _Quoted(round(float(base) * int(priced["duration"]), 6), "estimate", "duration_base")
    if isinstance(base, (int, float)) and not isinstance(base, bool) and _is_default_tier(_schema(meta).get("properties") or {}, priced):
        return _Quoted(float(base), "estimate", "base_price")
    return _Quoted(None, "unpriced")


async def route_gif_live(inputs: dict) -> dict:
    """#825: pure text GIF uses the catalog schema. A still is refused before catalog, quote, or POST."""
    if gif_image.requests_gif(inputs) and gif_image.has_still(inputs):
        raise WaveSpeedError(gif_image.refusal_text(), 400, kind="gifStillUnsupported")
    if inputs.get("custom") or not gif_image.requests_gif(inputs):
        return inputs
    try:
        cat = await catalog()
    except (WaveSpeedError, aiohttp.ClientError, asyncio.TimeoutError, AttributeError):
        cat = {}
    return gif_image.route_gif(inputs, {mid: _schema(m) for mid, m in (cat or {}).items()})


def _storyboard_jobs(inputs: dict) -> list[dict]:
    """Resolve the same ordered, non-empty shots for estimates and execution."""
    scenes = [sc for sc in inputs["scenes"] if isinstance(sc, dict) and str(sc.get("prompt") or "").strip()]
    if not scenes:
        raise WaveSpeedError("storyboard has no scenes", 400)
    base = {k: v for k, v in inputs.items() if k not in ("scenes", "image", "last_image")}
    jobs = []
    for i, sc in enumerate(scenes):
        shot = {**base, "prompt": str(sc["prompt"])}
        if sc.get("duration"):
            shot["duration"] = sc["duration"]
        if i == 0 and inputs.get("image"):
            shot["image"] = inputs["image"]
        if i == len(scenes) - 1 and inputs.get("last_image"):
            shot["last_image"] = inputs["last_image"]
        # Subsequent openings are populated by _poll_group, never by the global end.
        feature = "image_to_video" if i or shot.get("image") or shot.get("last_image") else "text_to_video"
        shot["feature"] = feature
        if base.get("custom"):
            # Custom workflows may use a catalog model outside the native picker.
            shot["model"] = base.get("model")
        else:
            shot["model"] = resolve_model(feature, base.get("model") if feature == base.get("feature") else None)
        jobs.append(shot)
    return jobs


async def _storyboard_price(jobs: list[dict]) -> tuple[float | None, str]:
    final = jobs[-1]
    if final.get("custom"):
        custom_model(final["model"], await catalog())
    if final.get("last_image"):
        # Validate both slots before a paid earlier shot can start. This marker
        # is local to schema validation and is never sent to a provider.
        pair = {**final, "image": "previous-shot"} if len(jobs) > 1 else final
        _validate_last_image(_schema((await catalog()).get(final["model"])), pair)
    total, sources = 0.0, set()
    for i, job in enumerate(jobs):
        price, source = await quote(job["model"], {**job, "image": "ref"} if i else job)
        total += price or 0.0
        sources.add(source)
    if "unpriced" in sources:
        return None, "unpriced"
    return round(total, 4), "quote" if sources == {"quote"} else "estimate"


async def estimate(inputs: dict) -> dict:
    """Estimated total for a job; a storyboard is priced as the sum of its scenes."""
    model_choice = None
    if isinstance(inputs.get("scenes"), list):
        price, source = await _storyboard_price(_storyboard_jobs(inputs))
        tier = ""
    else:
        if inputs.get("feature") == "move_object":
            inputs = move_erase_inputs(inputs)
        elif inputs.get("paste") is not None:
            inputs = region_inputs(inputs, (await clipped_paste(inputs))[1])
        if inputs.get("feature") == "mockup_surface":
            return {"price": None, "currency": "USD", "source": "none", "confirm_usd": confirm_usd(), "confirm": confirm_usd() == 0}
        inputs = await route_gif_live(inputs)
        routed = svg_image.route(inputs)
        if isinstance(routed, dict) and routed.get("svg_error"):
            err = routed["svg_error"]
            return {"price": None, "currency": "USD", "source": "rejected", "confirm_usd": confirm_usd(),
                    "confirm": False, "error": err["message"], "kind": err["kind"]}
        inputs = routed
        feature = feature_of(str(inputs.get("feature") or ""))
        model, model_choice = resolve_model_choice(feature, inputs)
        if any(inputs.get(k) is not None for k in MEDIA_LISTS):
            inputs = _reference_inputs(_schema((await catalog()).get(model)).get("properties") or {}, inputs)
        price, source = await quote(model, inputs)
        tier = tier_label(await priced_inputs(model, inputs))
        if feature == "structure_control" and price is not None:
            extra = await _steps_price(inputs)  # depth / sam3 map calls are paid too (#80)
            price = None if extra is None else round(float(price) + extra, 6)
    out = {"price": price, "currency": "USD", "source": source, "confirm_usd": confirm_usd(),
           "confirm": needs_confirm(price) if price is not None else (source == "unpriced" or confirm_usd() == 0)}
    if not isinstance(inputs.get("scenes"), list):
        out["model"] = model  # #825: quote names the same id submit will POST
        if model_choice:
            out["model_choice"] = model_choice
    if not isinstance(inputs.get("scenes"), list) and tier:
        out["tier"] = tier
    if not isinstance(inputs.get("scenes"), list) and feature == "transcribe" and duration_estimated(model, inputs):
        out["duration_estimated"] = True  # #185: 「读不到音频时长，按 60 秒估算」
    if inputs.get("gif_route"):
        params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
        out["gif_route"] = inputs["gif_route"]
        out["gif_note"] = inputs.get("gif_note") or ""
        out["gif"] = {"output_format": "gif", "frame_count": params.get("frame_count"),
                      "frame_duration_ms": params.get("frame_duration_ms"), "priced_as": "still"}
    if inputs.get("svg_route"):
        params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
        priced = await priced_inputs(model, inputs)
        out["svg_route"] = inputs["svg_route"]
        out["svg_note"] = inputs.get("svg_note") or ""
        out["tier"] = tier_label({**priced, "output_format": "svg"})
        out["svg"] = {
            "output_format": "svg", "n": 1, "model": model, "feature": "text_to_image",
            "addon_usd": svg_image.SVG_ADDON_USD, "priced_as": "still_plus_0.02",
            "quality": str(priced.get("quality") or "medium"),
            "resolution": str(priced.get("resolution") or "1k"),
            "quality_sent": params.get("quality") not in (None, ""),
        }
    return out


STRUCTURE_EXTRACT_MODEL = "wavespeed-ai/z-image-turbo/controlnet"
STRUCTURE_FILTER_MODEL = "wavespeed-ai/flux-controlnet-union-pro-2.0"


def _controls(inputs: dict) -> list[dict]:
    """All structure refs of a job (#80): `controls` list (each with its own `image`), or the legacy single `control`."""
    cs = inputs.get("controls")
    if isinstance(cs, list):
        return [c for c in cs if isinstance(c, dict)]
    c = inputs.get("control")
    return [{**c, "image": c.get("image") or inputs.get("image")}] if isinstance(c, dict) else []


def _full_window(c: dict) -> bool:
    return float(c.get("start", 0)) <= 0 and float(c.get("end", 100)) >= 100


def structure_model(mode: str, count: int = 1, full_window: bool = True) -> str:
    """Pose alone with the default 0-100 window uses z-image-turbo/controlnet, which extracts the skeleton
    itself (WaveSpeed has no pose estimator and z-image returns no pose map). z-image has no start/end, so a
    pose ref with a custom window, or mixed with other refs, goes to flux-controlnet-union-pro-2.0 with a
    soft-edge map of the pose reference instead of being dropped (#80)."""
    if mode in refprep.EXTRACTED and count == 1 and full_window:
        return STRUCTURE_EXTRACT_MODEL
    return STRUCTURE_FILTER_MODEL


def _structure_pick(inputs: dict) -> str:
    cs = _controls(inputs)
    c = cs[0] if cs else {}
    return structure_model(str(c.get("mode") or ""), len(cs), _full_window(c))


def _map_steps(inputs: dict) -> list[str]:
    """Features of the extra cloud map calls (depth-anything / sam3) a structure job runs before control.
    #135: a seg map is one caption call plus up to SEG_MAX_CLASSES sam3 calls. Nothing is recognised before the
    confirm, so the quote is that upper bound; the job is charged per class actually found."""
    steps: list[str] = []
    for c in _controls(inputs):
        mode = str(c.get("mode") or "")
        if mode not in refprep.CLOUD_MAP or _map_key(c) in _map_cache:
            continue
        if mode == "seg":
            steps += _seg_steps(str(c.get("image") or ""))
        else:
            steps.append(refprep.CLOUD_MAP[mode][0])
    return steps


SEG_NONE = "No segmentable objects found; only the one recognition call was charged"  # zh: jobs.segNone
SEG_ALL_BLACK = "Only classes with the same color as the background were found, so the map would be all black; stopped, only the recognition call was charged"  # zh: jobs.segAllBlack
_seg_cats: dict[str, list[str]] = {}
# #138: one sam3 mask per (image, class); a retry reruns only the classes that have no mask yet
_seg_masks: dict[tuple[str, str], bytes] = {}


def _seg_steps(image: str) -> list[str]:
    """Paid calls a seg map still needs. Before recognition: caption + SEG_MAX_CLASSES sam3 (upper bound).
    After (e.g. a retry): only the classes whose mask is not cached yet, no second caption."""
    if image in _seg_cats:
        return ["segment"] * sum(1 for l in _seg_cats[image] if (image, l) not in _seg_masks)
    return ["caption"] + ["segment"] * refprep.SEG_MAX_CLASSES


async def _seg_categories(image: str) -> list[str]:
    """#135: COCO classes in the image, from one captioner call (cached per image). Only called after the
    user confirmed: nothing is charged before the confirm dialog. None found -> SEG_NONE before any sam3
    call is made, so only the captioner was charged."""
    if image not in _seg_cats:
        text = await run_text({"feature": "caption", "image": image, "confirmed": True})
        _seg_cats[image] = refprep.seg_categories(text)
    if not _seg_cats[image]:
        raise WaveSpeedError(SEG_NONE, 422)
    if all(refprep.SEG_COLORS[l] == (0, 0, 0) for l in _seg_cats[image]):
        # upstream palette unchanged: class 0 (person) is black like unlabeled, so the map would be all black
        raise WaveSpeedError(SEG_ALL_BLACK, 422)
    return _seg_cats[image]




def _seg_max_splits(inputs: dict) -> int | None:
    """#135: upper bound of sam3 calls for the confirm dialog (no recognition before the confirm)."""
    n = sum(1 for f in _map_steps(inputs) if f == "segment")
    return n or None


async def _semantic_map(image: str) -> bytes:
    """Upstream OneFormer COCO seg map rebuilt in the cloud: caption -> sam3 per class -> upstream palette."""
    masks = []
    for label in await _seg_categories(image):
        if (image, label) not in _seg_masks:
            _seg_masks[(image, label)] = await _cloud_map("segment", {"apply_mask": False, "output_format": "png"}, image, refprep.seg_name(label))
        masks.append((label, _seg_masks[(image, label)]))
    return refprep.to_png(refprep.semantic_map(masks))


# #81: cloud maps (depth / normal / seg) already extracted for a preview, keyed on (src, mode, res), so the
# job that follows reuses the map with no second extraction or charge while those three are unchanged.
_map_cache: dict[tuple[str, str, int], bytes] = {}
_MAP_CACHE_MAX = 32


def _map_key(c: dict, res_default: int = 1024) -> tuple[str, str, int]:
    return (str(c.get("image") or ""), str(c.get("mode") or ""), int(c.get("res") or res_default))


async def _steps_price(inputs: dict) -> float | None:
    total = 0.0
    for feature in _map_steps(inputs):
        price, _ = await quote(resolve_model(feature, None), {})
        if price is None:
            return None
        total += float(price)
    return total


async def _source_bytes(value: str) -> bytes:
    if value.startswith(("http://", "https://")):
        # separate session: never send the WaveSpeed key to another host
        async with aiohttp.ClientSession() as plain, plain.get(value) as res:
            if res.status >= 400:
                raise WaveSpeedError(f"could not read reference image ({res.status})", 400)
            return await res.read()
    path = _local_path(value)
    if not path or not os.path.isfile(path):
        raise WaveSpeedError(f"input file not found: {value}", 400)
    return _read(path)


async def _prepped(session: aiohttp.ClientSession, value: str, mode: str, res: int = 1024, size=None, resize: str = "crop") -> str:
    data = refprep.process_bytes(await _source_bytes(value), mode, res, size, resize)
    return await _upload(session, "", data, f"ref-{mode}-{uuid.uuid4().hex[:8]}.png")


async def _cloud_map(feature: str, params: dict, image: str, prompt: str = "") -> bytes:
    """One paid map call (depth-anything-v3 / sam3-image); already covered by the confirmed estimate.
    #120: the seg map passes this generation's prompt to sam3-image as its text prompt."""
    outs = await run_raw({"feature": feature, "image": image, "params": dict(params), "confirmed": True,
                          **({"prompt": prompt} if prompt else {})})
    if not outs:
        raise WaveSpeedError(f"{feature} returned no map", 502)
    return await _source_bytes(str(outs[0]))


async def _control_map(c: dict, size, res_default: int = 1024, fresh: bool = False):
    mode = str(c.get("mode") or "")
    res, resize = int(c.get("res") or res_default), str(c.get("resize") or "crop")
    if mode in refprep.CLOUD_MAP:
        key = _map_key(c, res_default)
        data = None if fresh else _map_cache.get(key)  # fresh: 「重新提取」 forces a new paid extraction
        if data is None:
            feature, params = refprep.CLOUD_MAP[mode]
            data = await _semantic_map(str(c["image"])) if mode == "seg" else await _cloud_map(feature, params, str(c["image"]), str(c.get("prompt") or "").strip() if feature == "segment" else "")
            _map_cache.pop(key, None)  # the new map replaces the old entry
            if len(_map_cache) >= _MAP_CACHE_MAX:
                _map_cache.pop(next(iter(_map_cache)))
            _map_cache[key] = data
    else:
        data = await _source_bytes(str(c["image"]))
    # no pose estimator on WaveSpeed: on flux a pose ref guides through its soft-edge map
    return refprep.process_image(data, refprep.POSE_FALLBACK if mode in refprep.EXTRACTED else mode, res, size, resize)


def preview_estimate(inputs: dict) -> list[str]:
    """Map-call features a preview request would pay for: none when cached, unless `fresh` (re-extract)."""
    image, mode, res = str(inputs.get("image") or ""), str(inputs.get("mode") or ""), int(inputs.get("res") or 1024)
    if mode not in refprep.CLOUD_MAP or (not inputs.get("fresh") and (image, mode, res) in _map_cache):
        return []
    if mode == "seg":
        return ["caption"] + ["segment"] * refprep.SEG_MAX_CLASSES if inputs.get("fresh") else _seg_steps(image)
    return [refprep.CLOUD_MAP[mode][0]]


async def control_preview(inputs: dict) -> bytes:
    """Upstream previewControl (#81): the control map one structure / color ref produces, as PNG.
    Filtered modes are local Pillow filters (free); depth / normal / seg run their paid cloud map call
    first, so they go through the same cost confirmation as a job. Pose has no cloud estimator: the
    preview is the soft-edge map the flux path uses (the z-image default path extracts its skeleton itself)."""
    image, mode = str(inputs.get("image") or ""), str(inputs.get("mode") or "")
    if not image or not mode:
        raise WaveSpeedError("image and mode are required", 400)
    res = int(inputs.get("res") or 1024)
    # #81: `fresh` is 「重新提取」 — skip the cache, re-run (and re-confirm) the paid extraction
    fresh = bool(inputs.get("fresh"))
    # #109: one rule — preview_estimate says which map calls this request pays for (none when cached, unless fresh)
    prompt = str(inputs.get("prompt") or "").strip()
    if fresh and mode == "seg":
        # #138: re-extract drops recognition + per-class masks *before* the quote, so it always re-confirms
        # at the upper bound (the retry-only-missing-classes cache is for retries after a failure)
        _seg_cats.pop(image, None)
        for k in [k for k in _seg_masks if k[0] == image]:
            _seg_masks.pop(k)
    paid = [] if inputs.get("confirmed") else preview_estimate({"image": image, "mode": mode, "res": res, "fresh": fresh})
    splits = paid.count("segment") if paid and mode == "seg" else None
    capped = "caption" in paid
    if paid:
        price = 0.0
        for f in paid:
            p, _ = await quote(resolve_model(f, None), {})
            price = None if p is None or price is None else price + float(p)
        price = None if price is None else round(price, 6)
        if price is not None and needs_confirm(price):
            raise WaveSpeedError(f"control map preview costs about ${price}; confirm to continue", 409, confirm=float(price), seg_splits=splits, seg_capped=capped)
    if mode in refprep.COLOR:
        return refprep.process_bytes(await _source_bytes(image), mode, res)
    return refprep.to_png(await _control_map({"image": image, "mode": mode, "res": res, "prompt": prompt}, None, fresh=fresh))


async def _prepare(session: aiohttp.ClientSession, model: str, inputs: dict) -> dict:
    """Structure control (#80): every structure ref becomes the control model's fields with its knobs;
    color modes replace their reference with the processed image (upstream preprocessor nodes)."""
    controls = _controls(inputs)
    inputs = dict(inputs)
    inputs.pop("control", None)
    inputs.pop("controls", None)
    w, h = inputs.get("width"), inputs.get("height")
    size = (int(w), int(h)) if w and h else None
    controls = [c for c in controls if c.get("image")]
    if controls:
        params = dict(inputs.get("params") or {})
        strengths = [float(c.get("strength", 80)) / 100 for c in controls]
        if model == STRUCTURE_EXTRACT_MODEL:
            c = controls[0]
            # z-image takes the raw ref (WaveSpeed extracts the skeleton); apply the resolution / fit knobs before upload
            data = refprep.scale_fit(await _source_bytes(str(c["image"])), int(c.get("res") or 1024), size, str(c.get("resize") or "crop"))
            inputs["image"] = await _upload(session, "", refprep.to_png(data), f"ref-pose-{uuid.uuid4().hex[:8]}.png")
            params.update({"mode": "pose" if c.get("mode") == "pose" else "canny", "strength": min(1.0, strengths[0])})
        else:
            inputs.pop("image", None)
            maps = [await _control_map({**c, "prompt": inputs.get("prompt")}, size) for c in controls]
            img = maps[0] if len(maps) == 1 else refprep.composite(list(zip(maps, strengths)), size or maps[0].size)
            params.update({
                "control_image": await _upload(session, "", refprep.to_png(img), f"ref-control-{uuid.uuid4().hex[:8]}.png"),
                "controlnet_conditioning_scale": min(2.0, max(strengths)),
                # one control_image: the guidance window spans every ref's start..end
                "control_guidance_start": min(float(c.get("start", 0)) for c in controls) / 100,
                "control_guidance_end": max(float(c.get("end", 100)) for c in controls) / 100,
            })
        inputs["params"] = params
    prep = inputs.pop("prep", None)
    if prep and inputs.get("images"):
        inputs["images"] = [await _prepped(session, v, m) if m in refprep.COLOR else v for v, m in zip(inputs["images"], list(prep) + [None] * len(inputs["images"]))]
    return inputs


async def submit(inputs: dict, *, storyboard: dict | None = None) -> str:
    if inputs.get("feature") == "move_object":
        return await _submit_move(inputs)
    if inputs.get("paste") is not None:
        return await _submit_paste(inputs)
    if isinstance(inputs.get("scenes"), list):
        return await _submit_scenes(inputs)
    if inputs.get("feature") == "mockup_surface":
        return await _submit_surface(inputs)
    inputs = await route_gif_live(_snapshot_lists(inputs))
    routed = svg_image.route(inputs)
    if isinstance(routed, dict) and routed.get("svg_error"):
        err = routed["svg_error"]
        raise WaveSpeedError(err["message"], 400, kind=err["kind"])
    inputs = routed
    feature = feature_of(str(inputs.get("feature") or ""))
    if inputs.get("custom"):
        model = custom_model(inputs.get("model"), await catalog())
        model_choice = None
    else:
        model, model_choice = resolve_model_choice(feature, inputs)
    _check_limits()
    meta = (await catalog()).get(model)
    validate_user_ratio(_schema(meta), inputs, model)
    _reference_inputs(_schema(meta).get("properties") or {}, inputs, check_files=True)
    references = None
    if any(inputs.get(k) for k in MEDIA_LISTS):
        # A quote and the preceding uploads can both yield to edits.
        references = await asyncio.to_thread(_reference_digests, inputs)
    if inputs.get("last_image"):
        _validate_last_image(_schema(meta), inputs)
    if meta and needs_voice_sample(model, feature, _schema(meta), inputs):
        raise WaveSpeedError(VOICE_SAMPLE_MISSING, 400)
    lora_payload(_schema(meta).get("properties") or {}, inputs)  # #202: bad URL / unsupported model fails before any quote
    if feature == "segment" or model == SAM3_MODEL:
        inputs = await seg_prompts(inputs)
    if not inputs.get("confirmed"):
        splits = _seg_max_splits(inputs) if feature == "structure_control" else None
        capped = feature == "structure_control" and "caption" in _map_steps(inputs)
        price, source = await quote(model, inputs)
        if feature == "structure_control" and price is not None:
            extra = await _steps_price(inputs)
            price = None if extra is None else round(float(price) + extra, 6)
        gif_note = inputs.get("gif_note") if isinstance(inputs.get("gif_note"), str) else ""
        gif_body = _gif_confirm(inputs)
        if price is not None and needs_confirm(price):
            # expensive job: the page asks and resubmits with confirmed=true; #159 an estimate is labelled as one
            raise WaveSpeedError(f"{model} costs about ${price} per run; confirm to continue", 409, confirm=float(price), seg_splits=splits, seg_capped=capped,
                                 estimate=source == "estimate", tier=tier_label(await priced_inputs(model, inputs)), gif_note=gif_note, model=model, gif=gif_body, model_choice=model_choice)
        if source == "unpriced":
            # #159: no price for the submitted tier: never guess one, always ask (no amount, the tier is named)
            raise WaveSpeedError(f"{model}: no price for this tier; confirm to continue", 409, unpriced=True,
                                 tier=tier_label(await priced_inputs(model, inputs)), gif_note=gif_note, model=model, gif=gif_body, model_choice=model_choice)
        if references:
            current = await asyncio.to_thread(_reference_digests, inputs)
            for value, pinned in references.items():
                if current.get(value) != pinned:
                    raise WaveSpeedError(f"{pinned[0]} changed. Reattach the reference", 400)
    from .prompt_cap import PROMPT_CHAR_CAP, finalize_qwen_prompt
    if str(inputs.get("prompt") or "") and model in PROMPT_CHAR_CAP:
        hints = inputs.get("ref_hints") if isinstance(inputs.get("ref_hints"), list) else []
        final, blocked = finalize_qwen_prompt(model, str(inputs.get("prompt") or ""), hints)
        if blocked:
            raise WaveSpeedError(blocked, 400)
        inputs = dict(inputs)
        inputs["prompt"] = final
        inputs.pop("ref_hints", None)
    async with aiohttp.ClientSession(headers=_headers()) as session:
        expected = storyboard.get("_ending_digest") if storyboard else None
        if expected is not None and inputs.get("last_image"):
            path, data = await asyncio.to_thread(_checked_ending, str(inputs["last_image"]), expected)
            if storyboard.get("result"):
                raise WaveSpeedError("storyboard stopped before upload", 409)
            # Use the checked bytes directly, bypassing the path/mtime upload
            # cache and preventing another read after the content check.
            url = await _upload(session, path, data)
            del data
            if storyboard.get("result"):
                raise WaveSpeedError("storyboard stopped during upload", 409)
            inputs = {**inputs, "last_image": url}
        payload = await build_payload(session, _schema(meta), await _prepare(session, model, inputs), model,
                                      **({"references": references} if references else {}))
        # Media preparation awaits uploads. Check the owner again at the
        # last synchronous boundary before a potentially billable POST.
        if storyboard is not None and storyboard.get("result"):
            raise WaveSpeedError("storyboard stopped before submission", 409)
        _submits.append(time.time())
        # never auto-retry a submit: a retry could be charged twice
        try:
            async with session.post(f"{_base()}/api/v3/{model}", json=payload) as res:
                body = await _json(res)
                if res.status >= 400:
                    raise _status_error(res.status, body)
        except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError, OSError) as e:
            # #712: the request may have reached WaveSpeed (and been charged) but no request id came back
            raise await _no_task_id(model, feature, inputs, f"submit interrupted ({type(e).__name__})") from e
    task = ((body or {}).get("data") or {}).get("id")
    if not task:
        raise await _no_task_id(model, feature, inputs, "WaveSpeed did not return a task id")
    quoted = await _quoted(model, inputs)
    job = {"model": model, "feature": feature, "started": time.time(), "next_poll": time.time() + POLL_MIN,
           "inputs": _price_inputs(inputs), "quoted": quoted}
    cover_size = None
    if model_choice:
        job["model_choice"] = model_choice
    if svg_image.requests_svg(inputs):
        job["svg"] = True
    if inputs.get("opaque_output"):
        job["opaque_output"] = True
    if inputs.get("size_lock"):
        # The provider payload is built from the schema only, so this flag stays on the job.
        job["size_lock"] = True
        try:
            w, h = int(inputs.get("width")), int(inputs.get("height"))
        except (TypeError, ValueError):
            w = h = 0
        job["expect_pixels"] = (w, h) if w > 0 and h > 0 else None
        # P1 hotfix (#911): Sunburst cannot take exact pixels. A ratio-mode lock (set by the
        # Sunburst skill pins) checks ratio <= 1% and long side >= target instead.
        # #982: the same ratio-mode audit for any tier-only model (its payload carries no exact
        # `size`, only aspect_ratio + 1k/2k/4k), e.g. GPT Image Flare / Nano Banana / Recraft.
        # A model that took exact pixels (`size` in the payload) keeps the exact check.
        from .image_delivery import RATIO_COVER
        from .skill_size import RATIO_MODE, is_sunburst
        tier_only = "size" not in payload
        mode = inputs.get("size_lock_mode")
        if mode == RATIO_MODE and (is_sunburst(model) or tier_only):
            job["size_mode"] = RATIO_MODE
        elif (mode == RATIO_COVER and job["expect_pixels"] and "aspect_ratio" in payload
              and not {"size", "width", "height"}.intersection(payload)
              and feature in {"text_to_image", "image_edit"}
              and not (gif_image.requests_gif(inputs) or svg_image.requests_svg(inputs) or job.get("opaque_output"))):
            job["size_mode"] = RATIO_COVER
            cover_size = job["expect_pixels"]
    # Keep the fitted target with the paid task ID before its first poll.
    gen_ledger.record_submit(task, "wavespeed", model, feature, quoted, cover_size=cover_size)
    _jobs[task] = job
    log.info("WaveSpeed task %s submitted (%s)", task, model)
    await _record_submit_usage(task, model, feature, inputs)  # #498 Usage ledger (submit quote)
    return task



# #45 region edit / move object, like the original local graphs (upstream touchGraph / moveGraph at 5146230^1):
# only a crop goes to the cloud model; its result is pasted back with the mask (ImageCompositeMasked), so every
# pixel outside the mask stays byte-identical. Move object never calls an edit model: cloud erase on a crop around
# the old spot (mask grown 12 px, tapered, like GrowMask), then the original object pixels are composited locally.
TOUCH_PAD, TOUCH_MIN = 0.25, 384


def masked_edit_model() -> str | None:
    """#45/#133: default model for edits with a selection or brushed mask (api/auto_models.json image_edit.masked)."""
    from .auto_models import load_table
    model = (load_table().get("image_edit", {}).get("masked") or {}).get("model")
    ids = {m["id"] for m in load_config()["features"].get("image_edit", {}).get("models", [])}
    if model and model not in ids:
        log.warning("masked edit model %s is not in the image_edit catalog; falling back to the image_edit default", model)
        return None
    return model


def crop_around(region: dict, w: int, h: int) -> dict:
    """Same box as cropAround in src/actions.ts (25% pad, at least 384 px, multiple of 8, clamped)."""
    def grow(length, full):
        return min(full, max(length * (1 + TOUCH_PAD * 2), TOUCH_MIN))
    cw = min(w, round(grow(region["w"], w) / 8) * 8)
    ch = min(h, round(grow(region["h"], h) / 8) * 8)

    def clamp(v, size, full):
        return round(min(max(v, 0), full - size))
    return {"x": clamp(region["x"] + region["w"] / 2 - cw / 2, cw, w), "y": clamp(region["y"] + region["h"] / 2 - ch / 2, ch, h), "w": cw, "h": ch}


def mask_array(data: bytes, size: tuple[int, int] | None = None):
    """ComfyArt mask (white, target cut out) -> float mask 0..1, 1 = target (LoadImageMask channel alpha, inverted)."""
    import numpy as np
    from PIL import Image
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    if size and img.size != size:
        img = img.resize(size, Image.NEAREST)
    return 1.0 - np.asarray(img.getchannel("A"), dtype=np.float32) / 255.0


def mask_png(m) -> bytes:
    """Float mask -> ComfyArt mask file (white, alpha 0 where the mask is 1)."""
    import numpy as np
    from PIL import Image
    a = np.clip(np.round((1.0 - m) * 255.0), 0, 255).astype(np.uint8)
    rgba = np.dstack([np.full_like(a, 255)] * 3 + [a])
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def grow_mask(m, expand: int = 12):
    """ComfyUI GrowMask(expand, tapered_corners=True): grey dilation with a cross footprint, `expand` times."""
    import numpy as np
    out = m.copy()
    for _ in range(expand):
        p = np.pad(out, 1, mode="edge")
        out = np.maximum.reduce([p[1:-1, 1:-1], p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]])
    return out


def feather_mask(m, radius: int = 6):
    """Soft outer edge for a paste-back mask (like the brush's soft edge on region edits): grow by `radius`,
    box-blur by `radius`, never below the hard mask, so the hole stays fully covered and blends outward."""
    import numpy as np
    if radius <= 0:
        return m
    g = np.pad(grow_mask(m, radius), radius, mode="edge").astype(np.float32)
    k = 2 * radius + 1
    for axis in (0, 1):
        c = np.cumsum(np.pad(g, [(1, 0) if a == axis else (0, 0) for a in (0, 1)]), axis=axis)
        g = (np.take(c, range(k, c.shape[axis]), axis=axis) - np.take(c, range(0, c.shape[axis] - k), axis=axis)) / k
        g = np.pad(g, [(radius, radius) if a == axis else (0, 0) for a in (0, 1)], mode="edge")
    return np.maximum(m, g[radius:-radius, radius:-radius])


def bbox(m) -> dict | None:
    import numpy as np
    ys, xs = np.nonzero(m > 0)
    if not len(xs):
        return None
    return {"x": int(xs.min()), "y": int(ys.min()), "w": int(xs.max() - xs.min() + 1), "h": int(ys.max() - ys.min() + 1)}


def composite(dest, src, x: int, y: int, m):
    """ImageCompositeMasked(resize_source=False): src pasted at (x, y) through mask m, clipped to dest.
    Where m == 0 the destination bytes are kept as they are (never re-quantised)."""
    import numpy as np
    out = dest.copy()
    H, W = dest.shape[:2]
    h, w = src.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return out
    s = src[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)
    mm = m[y0 - y:y1 - y, x0 - x:x1 - x][..., None]
    d = dest[y0:y1, x0:x1].astype(np.float32)
    mixed = np.clip(np.round(d * (1.0 - mm) + s * mm), 0, 255).astype(np.uint8)
    out[y0:y1, x0:x1] = np.where(mm > 0, mixed, dest[y0:y1, x0:x1])
    return out


def _edit_pixels(data: bytes):
    """Region coordinates and canvas masks are already in display space."""
    from PIL import Image
    from ..bot.ref_orientation import display_pixels

    with Image.open(io.BytesIO(data)) as image:
        image.load()  # PNG orientation can follow the pixel data.
        return display_pixels(image).convert("RGB")


def _rgb(data: bytes, size: tuple[int, int] | None = None):
    import numpy as np
    img = _edit_pixels(data)
    if size and img.size != size:
        img = img.resize(size, Image.BICUBIC)  # ImageScale bicubic
    return np.asarray(img).copy()


def _png(arr) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(arr, "RGB").save(buf, format="PNG")
    return buf.getvalue()


def _save_input(data: bytes, prefix: str) -> str:
    name = f"ws_{prefix}_{uuid.uuid4().hex[:10]}.png"
    root = folder_paths.get_input_directory()
    os.makedirs(root, exist_ok=True)
    _write(os.path.join(root, name), data)
    return f"{name} [input]"


def paste_box(inputs: dict) -> dict | None:
    p = inputs.get("paste")
    if isinstance(p, dict) and all(isinstance(p.get(k), (int, float)) for k in ("x", "y", "w", "h")) and p["w"] > 0 and p["h"] > 0:
        return {k: int(round(p[k])) for k in ("x", "y", "w", "h")}
    return None


def clip_box(box: dict, W: int, H: int) -> dict | None:
    """Paste box clipped to the image bounds; None when nothing is left."""
    x0, y0 = max(0, box["x"]), max(0, box["y"])
    x1, y1 = min(W, box["x"] + box["w"]), min(H, box["y"] + box["h"])
    if x1 <= x0 or y1 <= y0:
        return None
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


async def clipped_paste(inputs: dict) -> tuple[dict, dict, bytes]:
    """(requested box, box clipped to the original image, original bytes). 400 before anything is sent or charged."""
    region_inputs(inputs)
    box = paste_box(inputs)
    orig = await _source_bytes(str(inputs.get("image") or ""))
    from PIL import Image
    from ..bot.ref_orientation import header_orientation

    with Image.open(io.BytesIO(orig)) as img:
        W, H = img.size
        if header_orientation(img, orig) in (5, 6, 7, 8):
            W, H = H, W
    clipped = clip_box(box, W, H)
    if not clipped:
        raise WaveSpeedError("region edit: the selection box is outside the image", 400)
    return box, clipped, orig


def region_inputs(inputs: dict, clipped: dict | None = None) -> dict:
    """The edit job that actually runs for a pasted region edit: only the crop, at crop size, mask not sent.
    estimate() and submit() both use this, so the quote is for the submitted size/tier (#183 approach)."""
    box = paste_box(inputs)
    if not box or not inputs.get("image") or not inputs.get("mask"):
        raise WaveSpeedError("region edit: the selection box is empty", 400)
    sub = {k: v for k, v in inputs.items() if k not in ("paste", "mask")}
    size = clipped or box
    sub["width"], sub["height"] = size["w"], size["h"]
    if not sub.get("model") and not sub.get("custom"):
        picked = masked_edit_model()
        if picked:
            sub["model"] = picked
    return sub


def move_erase_inputs(inputs: dict) -> dict:
    """Move object runs one cloud job: the erase_region default model (never an edit model)."""
    return {"feature": "erase_region", **({"confirmed": True} if inputs.get("confirmed") else {})}


async def _submit_paste(inputs: dict) -> str:
    req, box, orig = await clipped_paste(inputs)  # 400 on an empty/out-of-bounds box, before anything is sent
    import numpy as np
    full = mask_array(await _source_bytes(str(inputs.get("mask") or "")), (req["w"], req["h"]))
    ox, oy = box["x"] - req["x"], box["y"] - req["y"]
    m = full[oy:oy + box["h"], ox:ox + box["w"]]
    if bbox(m) is None:
        raise WaveSpeedError("region edit: the selection is empty", 400)
    mask = mask_png(m)
    with _edit_pixels(orig) as img:
        if clip_box(req, *img.size) != box:
            raise WaveSpeedError("region edit: inconsistent display bounds", 400)
        crop = img.crop((box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]))
        buf = io.BytesIO()
        crop.save(buf, format="PNG")
    sub = {**region_inputs(inputs, box), "image": _save_input(buf.getvalue(), "crop")}
    task = await submit(sub)
    group = f"pb-{task}"
    _jobs[group] = {"paste": task, "orig": orig, "mask": mask, "box": box, "started": time.time(), "next_poll": 0.0, "done": False}
    return group


async def _submit_move(inputs: dict) -> str:
    import numpy as np
    orig = await _source_bytes(str(inputs.get("image") or ""))
    rgb = _rgb(orig)
    H, W = rgb.shape[:2]
    m = mask_array(await _source_bytes(str(inputs.get("mask") or "")), (W, H))
    src_box = bbox(m)
    if not src_box:
        raise WaveSpeedError("move object: the selection is empty", 400)
    grown = grow_mask(m, 12)
    box = crop_around(bbox(grown), W, H)
    sl = np.s_[box["y"]:box["y"] + box["h"], box["x"]:box["x"] + box["w"]]
    sub = {**move_erase_inputs(inputs), "image": _save_input(_png(rgb[sl]), "mvcrop"), "mask": _save_input(mask_png(grown[sl]), "mvmask")}
    task = await submit(sub)
    group = f"mv-{task}"
    to = {"x": src_box["x"] + int(round(float(inputs.get("dx") or 0))), "y": src_box["y"] + int(round(float(inputs.get("dy") or 0)))}
    _jobs[group] = {"move": task, "orig": orig, "m": m, "grown": grown, "box": box, "from": src_box, "to": to,
                    "started": time.time(), "next_poll": 0.0, "done": False}
    return group


def paste_result(orig: bytes, mask: bytes, box: dict, result: bytes) -> bytes:
    """touchGraph: ImageScale(result -> crop size, bicubic) + ImageCompositeMasked(original, at crop, crop mask)."""
    dest = _rgb(orig)
    src = _rgb(result, (box["w"], box["h"]))
    return _png(composite(dest, src, box["x"], box["y"], mask_array(mask, (box["w"], box["h"]))))


def move_result(orig: bytes, m, grown, box: dict, src_box: dict, to: dict, erased: bytes) -> bytes:
    """moveGraph: erase result (crop) pasted back through the grown mask, then ImageCrop+CropMask of the object
    from the original composited at the new spot (x/y clamped at 0 like the original graph)."""
    import numpy as np
    rgb = _rgb(orig)
    sl = np.s_[box["y"]:box["y"] + box["h"], box["x"]:box["x"] + box["w"]]
    hole = feather_mask(grown)  # soft hole edge; the moved object below keeps its own hard mask (product ruling)
    out = composite(rgb, _rgb(erased, (box["w"], box["h"])), box["x"], box["y"], hole[sl])
    fs = np.s_[src_box["y"]:src_box["y"] + src_box["h"], src_box["x"]:src_box["x"] + src_box["w"]]
    out = composite(out, rgb[fs], max(0, to["x"]), max(0, to["y"]), m[fs])
    return _png(out)


async def _poll_wrapped(group: str, job: dict) -> dict:
    task = job.get("paste") or job.get("move")
    entry = (await poll(task)).get(f"ws:{task}") or {}
    status = entry.get("status") or {}
    if status.get("status_str") == "error":
        job["done"] = True
        job["result"] = _history(group, "failed", status.get("messages") or [], {})
        return job["result"]
    if not status.get("completed"):
        return _history(group, "processing", [], {})
    img = (((entry.get("outputs") or {}).get("ws") or {}).get("images") or [None])[0]
    if img is None:
        return _fail(group, "region edit finished without output")
    out = {"filename": f"ws_{_media_key(group)}_{'paste' if job.get('paste') else 'move'}.png", "subfolder": SUBFOLDER, "type": "output"}
    try:
        result = _read(_ref_path(img))
        data = (paste_result(job["orig"], job["mask"], job["box"], result) if job.get("paste")
                else move_result(job["orig"], job["m"], job["grown"], job["box"], job["from"], job["to"], result))
        os.makedirs(os.path.dirname(_ref_path(out)), exist_ok=True)
        _write(_ref_path(out), data)
    except (OSError, ValueError) as e:
        return _fail(group, f"paste back failed: {e}")
    job["done"] = True
    job["result"] = _history(group, "completed", [], {"ws": {"images": [out]}})
    return job["result"]

def _local_ending(value: str) -> str:
    try:
        path = _local_path(value)
        if path and os.path.isfile(path):
            return path
    except (OSError, ValueError, TypeError):
        pass
    raise WaveSpeedError("storyboard last_image unavailable. Reattach the closing image", 400)


def _ending_digest(value: str) -> str:
    # A board may stay queued for minutes. Keep a fingerprint, not another copy
    # of a potentially large private asset, and do not trust filename or mtime.
    digest = hashlib.sha256()
    try:
        with open(_local_ending(value), "rb") as f:
            for chunk in iter(lambda: f.read(256 * 1024), b""):
                digest.update(chunk)
            if not f.tell():
                raise WaveSpeedError("storyboard last_image is empty", 400)
    except OSError as exc:
        raise WaveSpeedError("cannot read storyboard last_image", 400) from exc
    return digest.hexdigest()


def _checked_ending(value: str, expected: str) -> tuple[str, bytes]:
    path = _local_ending(value)
    try:
        data = _read(path)
    except OSError as exc:
        raise WaveSpeedError("cannot read storyboard last_image", 400) from exc
    if hashlib.sha256(data).hexdigest() != expected:
        raise WaveSpeedError("storyboard last_image changed. Reattach the closing image", 409)
    return path, data


async def _submit_scenes(inputs: dict) -> str:
    """Storyboard: scenes run one after another on image-to-video, each starting from the
    previous clip's last frame; the clips are then concatenated locally (no model)."""
    jobs = _storyboard_jobs(inputs)
    ending = jobs[-1].get("last_image")
    digest = None
    if len(jobs) > 1 and ending and not str(ending).startswith(("https://", "http://", "data:")):
        digest = await asyncio.to_thread(_ending_digest, str(ending))
    price, source = await _storyboard_price(jobs)
    total = price or 0.0
    if not inputs.get("confirmed"):
        if source == "unpriced":
            raise WaveSpeedError(f"{len(jobs)} scenes: no price for this tier; confirm to continue", 409, unpriced=True)
        if needs_confirm(total):
            raise WaveSpeedError(f"{len(jobs)} scenes cost about ${total:.2f}; confirm to continue", 409,
                                 confirm=round(total, 2), estimate=source == "estimate")
    for job in jobs:
        job["confirmed"] = True
    first = await submit(jobs[0])
    group = f"sb-{first}"
    params = inputs.get("params")
    muted = isinstance(params, dict) and params.get("generate_audio") is False
    _jobs[group] = {"group": [first], "muted": muted, "_ending_digest": digest,
                    "pending": jobs[1:], "clips": [], "started": time.time(), "next_poll": 0.0, "done": False}
    return group


async def _submit_surface(inputs: dict) -> str:
    """Mockup surface (upstream mockup-surface.api.json): depth map + subject mask of one photo.
    Depth Anything replaces DepthAnythingV2Preprocessor, the background remover replaces BiRefNet."""
    if not inputs.get("image"):
        raise WaveSpeedError("mockup needs an image", 400)
    image = inputs["image"]
    depth = await submit({"feature": "depth_estimation", "image": image, "params": {"colormap": "grayscale", "output_format": "png"}})
    cut = await submit({"feature": "remove_background", "image": image, "png": True})
    group = f"ms-{depth}"
    _jobs[group] = {"surface": [depth, cut], "started": time.time(), "next_poll": 0.0, "done": False}
    return group


def cutout_to_mask(data: bytes) -> bytes:
    """Background-remover cutout (subject on transparent) -> white subject on black, like MaskToImage."""
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    alpha = img.convert("RGBA").getchannel("A")
    buf = io.BytesIO()
    alpha.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


async def _poll_surface(group: str, job: dict) -> dict:
    refs = []
    for task in job["surface"]:
        entry = (await poll(task)).get(f"ws:{task}") or {}
        status = entry.get("status") or {}
        if status.get("status_str") == "error":
            job["done"] = True
            job["result"] = _history(group, "failed", status.get("messages") or [], {})
            return job["result"]
        if not status.get("completed"):
            return _history(group, "processing", [], {})
        img = (((entry.get("outputs") or {}).get("ws") or {}).get("images") or [None])[0]
        if img is None:
            return _fail(group, "mockup surface finished without output")
        refs.append(img)
    depth, cut = refs
    mask = {"filename": f"ws_{_media_key(group)}_mask.png", "subfolder": SUBFOLDER, "type": "output"}
    try:
        _write(_ref_path(mask), cutout_to_mask(_read(_ref_path(cut))))
    except (OSError, ValueError) as e:
        return _fail(group, f"mockup mask failed: {e}")
    job["done"] = True
    job["result"] = _history(group, "completed", [], {"ws": {"images": [depth]}, "mask": {"images": [mask]}})
    return job["result"]


def _display_geometry(stream, frame):
    from .bot_media import display_geometry

    try:
        return display_geometry(stream, frame, even=True)
    except ValueError as exc:
        raise WaveSpeedError(str(exc)) from exc


def _last_frame(video_path: str, out_path: str) -> None:
    import av  # ships with ComfyUI
    last = None
    with av.open(video_path) as box:
        if not box.streams.video:
            raise WaveSpeedError("storyboard clip has no video")
        video = playback_video(box)
        frames, _ = playback_frames(box, video, alpha_error=WaveSpeedError)
        for frame in frames:
            last = frame
        if last is None:
            raise WaveSpeedError("storyboard clip has no frames")
        size, op = _display_geometry(video, last)
    image = frame_image(last)
    if op is not None:
        image = image.transpose(op)
    if image.size != size:
        image = image.resize(size)
    image.save(out_path)


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError as e:
            raise WaveSpeedError("ffmpeg is needed to join storyboard clips") from e
    return exe


class _SceneMedia(NamedTuple):
    video_index: int  # Absolute input stream index, including audio and artwork.
    size: tuple[int, int]
    audio_index: int | None
    origin: Fraction
    cut: Fraction
    length: Fraction
    tail: Fraction
    constant: bool
    synthetic_step: Fraction | None
    alpha: bool
    decoder: str | None
    matrix: int | None


def _scene_media(path: str, skip: bool, *, muted: bool) -> _SceneMedia | None:
    """Use the presentation clock. The first (duplicate) picture can itself be a hold."""
    import av

    with av.open(path) as box:
        if not box.streams.video:
            raise WaveSpeedError("storyboard clip has no video")
        video = playback_video(box)
        frames, decoder = playback_frames(box, video, alpha_error=WaveSpeedError)
        first = next(frames, None)
        if first is None:
            raise WaveSpeedError("storyboard clip has no frames")
        size, _ = _display_geometry(video, first)
        alpha = frame_has_alpha(first)
        rate = video.average_rate or video.guessed_rate
        step = 1 / rate if rate and rate > 0 else None
        if first.pts is None and not step:
            raise WaveSpeedError("storyboard clip has no frame clock")
        origin = (first.pts * (first.time_base or video.time_base) if first.pts is not None
                  else (video.start_time or 0) * video.time_base)
        previous = origin
        last = first
        second = interval = None
        constant = True
        for frame in frames:
            if frame_has_alpha(frame) != alpha:
                raise WaveSpeedError("storyboard clip changed its alpha format")
            if first.pts is None:
                if frame.pts is not None:
                    raise WaveSpeedError("storyboard clip has an incomplete presentation clock")
                current = previous + step
            elif frame.pts is not None:
                current = frame.pts * (frame.time_base or video.time_base)
            else:
                raise WaveSpeedError("storyboard clip lost its presentation timestamp")
            if current <= previous:
                raise WaveSpeedError("storyboard clip has non-increasing timestamps")
            if second is None:
                second = current
                interval = second - origin
            constant = constant and current - previous == interval
            previous, last = current, frame
        if skip and second is None:
            return None

        # Older PyAV builds might only expose a duration on the stream.
        tail = (getattr(last, "duration", None) or 0) * (last.time_base or video.time_base)
        if tail <= 0 and video.duration:
            tail = (video.start_time or 0) * video.time_base + video.duration * video.time_base - previous
        if tail <= 0:
            if not constant or not (interval or step):
                raise WaveSpeedError("storyboard clip has no final frame duration")
            tail = interval or step
        start = second if skip else origin
        # Only normalize ordinary limited-range SDR shots. Do not guess a
        # matrix for RGB, transparent sources, full-range video or HDR.
        matrix = (first.colorspace if first.format.name in ("yuv420p", "yuv422p", "yuv444p")
                  and first.color_range in (0, 1) and getattr(first, "color_trc", None) not in (16, 18) else None)
        audio = None if muted else playback_audio(box)
        return _SceneMedia(video.index, size, audio.index if audio is not None else None, origin, start - origin,
                           previous + tail - start, tail, constant and interval in (None, tail),
                           step if first.pts is None else None, alpha, decoder, matrix)


def _fit_scene(size, canvas):
    # Preserve the first scene's display canvas. Letterbox instead of cutting artwork.
    w, h = size
    width, height = canvas
    ratio = min(width / w, height / h)
    x = max(2, 2 * round(w * ratio / 2))
    y = max(2, 2 * round(h * ratio / 2))
    return f"scale={x}:{y},setsar=1,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"


def _concat(paths: list[str], out_path: str, *, muted: bool = False) -> None:
    args = [_ffmpeg(), "-y", "-loglevel", "error", "-copyts"]
    media = []
    for index, path in enumerate(paths):
        clip = _scene_media(path, skip=index > 0, muted=muted)
        if clip is not None:
            if clip.decoder:
                args += [f"-c:{clip.video_index}", clip.decoder]
            args += ["-i", path]
            media.append(clip)
    sound = any(clip.audio_index is not None for clip in media)
    parts = []
    # An untagged opener can make interleave discard later BT.709 tags
    # without converting the samples. Keep the opening shot's BT.601 decoder
    # fallback, converting in YUV to avoid a lossy 8-bit RGB round trip.
    matrices = {clip.matrix for clip in media}
    use_601 = media[0].matrix == 2 and 1 in matrices and matrices <= {1, 2, 5, 6}
    canvas = media[0].size
    tail = media[-1].tail
    constant = all(clip.constant and clip.tail == tail for clip in media)
    offset = Fraction(0)
    for i, clip in enumerate(media):
        # Give each retained frame its absolute output time. The concat filter
        # estimates a segment's end from its mean spacing, losing long holds.
        clock = f"N*{clip.synthetic_step}/TB" if clip.synthetic_step else "PTS-STARTPTS"
        # Composite before scaling so hidden colors cannot bleed into soft edges.
        # In-place multiplication keeps the source clock, including VFR holds.
        matte = "format=gbrap,premultiply=inplace=1:planes=7,format=gbrp," if clip.alpha else ""
        color = ""
        if use_601:
            if clip.matrix == 1:
                color = "colormatrix=bt709:bt601,"
            color += "setparams=colorspace=smpte170m,"
        parts.append(f"[{i}:{clip.video_index}]trim=start_frame={int(i > 0)},{matte}{_fit_scene(clip.size, canvas)},{color}"
                     f"settb=AVTB,setpts={clock}+{round(offset * 1000000)}[v{i}]")
        if sound:
            start = round(clip.cut * 48000)
            end = start + round((offset + clip.length) * 48000) - round(offset * 48000)
            source = (f"[{i}:{clip.audio_index}]asetpts=PTS-({clip.origin})/TB,aresample=48000:async=1:first_pts=0,"
                      f"aformat=channel_layouts=stereo,apad=whole_len={end}" if clip.audio_index is not None
                      else "anullsrc=r=48000:cl=stereo")
            parts.append(f"{source},atrim=start_sample={start}:end_sample={end},asetpts=N/SR/TB[a{i}]")
        offset += clip.length
    n = len(media)
    join = f"interleave=n={n}:duration=longest" if n > 1 else "null"
    parts.append("".join(f"[v{i}]" for i in range(n)) + join + "[v]")
    output = ["-map", "[v]", "-pix_fmt", "yuv420p"]
    if sound:
        parts.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[a]")
        output += ["-map", "[a]", "-c:a", "aac"]
    if constant:
        output += ["-r", str(1 / tail)]
    else:
        # MP4 uses adjacent DTS deltas except for the final packet.
        output += ["-fps_mode", "passthrough", "-enc_time_base", "1:90000", "-bf", "0",
                   "-bsf:v", f"setts=duration={round(90000 * tail)}"]
    subprocess.run(args + ["-filter_complex", ";".join(parts), *output, out_path], check=True)


def _media_key(task: str) -> str:
    """Use the full provider ID for storage, including intermediate group files."""
    # Keep short test/local IDs readable. Never hit an ambiguous legacy 12/15-char
    # truncated filename or put arbitrary provider characters in a path.
    if re.fullmatch(r"[a-z0-9-]{1,11}", task):
        return task
    return "id-" + hashlib.sha256(task.encode("utf-8")).hexdigest()


def _ref_path(ref: dict) -> str:
    return os.path.join(os.path.abspath(folder_paths.get_output_directory()), ref["subfolder"], ref["filename"])


async def _poll_group(group: str, job: dict) -> dict:
    if job.get("result"):
        return job["result"]
    task = job["group"][-1]
    entry = (await poll(task)).get(f"ws:{task}") or {}
    if job.get("result"):
        return job["result"]
    status = entry.get("status") or {}
    if status.get("status_str") == "error":
        job["done"] = True
        job["result"] = _history(group, "failed", status.get("messages") or [], {})
        return job["result"]
    if not status.get("completed"):
        return _history(group, "processing", [], {})
    clip = (((entry.get("outputs") or {}).get("ws") or {}).get("images") or [None])[0]
    if clip is None:
        return _fail(group, "storyboard scene finished without a clip")
    job["clips"].append(clip)
    try:
        if job["pending"]:
            nxt = job["pending"].pop(0)
            name = f"ws_{_media_key(group)}_last{len(job['clips'])}.png"
            os.makedirs(folder_paths.get_input_directory(), exist_ok=True)
            await asyncio.to_thread(_last_frame, _ref_path(clip), os.path.join(folder_paths.get_input_directory(), name))
            # Explicit stop during extraction must not start another cloud job.
            if job.get("result"):
                return job["result"]
            scene = await submit({**nxt, "image": f"{name} [input]"}, storyboard=job)
            job["group"].append(scene)
            if job.get("result"):
                _detach_scene(job)
            return job.get("result") or _history(group, "processing", [], {})
        out = {"filename": f"ws_{_media_key(group)}_storyboard.mp4", "subfolder": SUBFOLDER, "type": "output"}
        options = {"muted": True} if job.get("muted") else {}
        await asyncio.to_thread(_concat, [_ref_path(c) for c in job["clips"]], _ref_path(out), **options)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        return job.get("result") or _fail(group, f"storyboard failed: {e}")
    except WaveSpeedError as e:
        return job.get("result") or _fail(group, str(e))
    except Exception as e:
        # The scene was consumed. Never replay a possibly accepted submission.
        log.error("storyboard handoff failed (%s)", type(e).__name__)
        return job.get("result") or _fail(group, f"storyboard failed: {type(e).__name__}")
    if job.get("result"):
        return job["result"]
    job["done"] = True
    job["result"] = _history(group, "completed", [], {"ws": {"images": [out]}})
    return job["result"]


def _ext(url: str, default: str) -> str:
    ext = os.path.splitext(url.split("?", 1)[0])[1].lower()
    return ext if 1 < len(ext) <= 5 else default


def output_ext(url: str, data: bytes = b"", content_type: str = "") -> str:
    """#825: a GIF body is saved as .gif even when the CDN url has no extension.
    #826: SVG bytes are named .svg. Admission still decides whether they may be stored."""
    if svg_image.looks_like_svg(data, content_type, url):
        return ".svg"
    if data.startswith((b"GIF87a", b"GIF89a")) or "image/gif" in (content_type or "").lower():
        return ".gif"
    return _ext(url, ".png")


async def _download(session: aiohttp.ClientSession, task: str, index: int, url: str) -> dict:
    root = os.path.abspath(folder_paths.get_output_directory())
    async with session.get(url) as res:
        if res.status >= 500 or res.status == 429:
            raise _Transient(f"download HTTP {res.status}")
        if res.status >= 400:
            raise WaveSpeedError(f"downloading WaveSpeed output failed ({res.status})")
        data = await res.read()
        ctype = res.headers.get("Content-Type", "")
    svg_job = bool((_jobs.get(task) or {}).get("svg"))
    if svg_job or svg_image.looks_like_svg(data, ctype, url):
        verdict = svg_image.isolated_admit(data)
        if verdict.status == "rejected" or verdict.download is None or verdict.preview_png is None:
            raise WaveSpeedError(verdict.message, 400, kind=verdict.kind or "svgRejected")
        filename = f"ws_{_media_key(task)}_{index}.svg"
        path = os.path.join(root, SUBFOLDER, filename)
        preview = f"ws_{_media_key(task)}_{index}.preview.png"
        if not os.path.isfile(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _write(path, verdict.download)
            _write(os.path.join(root, SUBFOLDER, preview), verdict.preview_png)
        return {"filename": filename, "subfolder": SUBFOLDER, "type": "output",
                "svg_preview": preview, "svg_state": verdict.status, "svg_message": verdict.message}
    if (_jobs.get(task) or {}).get("opaque_output"):
        from .image_delivery import flatten_opaque
        flat = flatten_opaque(data)
        if flat is not data:
            data = flat
            ctype = "image/png"
            url = url.split("?", 1)[0] + ".png"
    filename = f"ws_{_media_key(task)}_{index}{output_ext(url, data, ctype)}"
    path = os.path.join(root, SUBFOLDER, filename)
    if not os.path.isfile(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _write(path, data)
    return {"filename": filename, "subfolder": SUBFOLDER, "type": "output"}


def _history(task: str, status: str, messages: list, outputs: dict) -> dict:
    done = status in ("completed", "failed")
    entry = {"status": {"completed": done, "status_str": "error" if status == "failed" else status, "messages": messages}, "outputs": outputs}
    if done:
        entry["generation_succeeded"] = status == "completed"  # #712
    job = _jobs.get(task) or {}
    if job.get("model_choice"):
        entry["model_choice"] = job["model_choice"]  # #825: pill survives poll/refresh
    if job.get("model") and "model" not in entry:
        entry["model"] = job["model"]
    return {f"ws:{task}": entry}


def stamp_wait_charge(result: dict, task: str, cost, *, refunded: bool = False) -> dict:
    """Put the completed attempt's charge on the wait payload as fields.

    ``charged`` is true because the job finished. ``refunded`` is explicit.
    The amount is the quoted cost when one was recorded.
    """
    if not isinstance(result, dict):
        return result
    entry = result.get(f"ws:{task}")
    if not isinstance(entry, dict):
        return result
    entry["charged"] = True
    entry["refunded"] = bool(refunded)
    if cost is not None:
        entry["charged_usd"] = cost
    messages = (entry.get("status") or {}).get("messages") or []
    for message in messages:
        if isinstance(message, (list, tuple)) and len(message) > 1 and isinstance(message[1], dict):
            message[1]["charged"] = True
            message[1]["refunded"] = bool(refunded)
            if cost is not None:
                message[1]["charged_usd"] = cost
    return result


def completed_noise_failure(task: str, job: dict, blobs: list) -> dict | None:
    """A finished opaque-output image that is full-frame noise is a charged failure.

    The history is ``failed``, not completed. Outputs stay empty, so nothing is
    placed on the canvas. ``charged`` and ``refunded`` are fields on that payload.
    """
    if not isinstance(job, dict) or not job.get("opaque_output"):
        return None
    from .image_delivery import image_is_full_frame_noise
    for blob in blobs or []:
        if blob and image_is_full_frame_noise(blob):
            cost = job.get("quoted")
            result = _fail(task, WaveSpeedError(
                "full-frame noise is not a deliverable",
                502, kind="noOutput", charged=cost,
            ))
            return stamp_wait_charge(result, task, cost, refunded=False)
    return None


def _fail(task: str, message: "str | WaveSpeedError") -> dict:
    info: dict = {"exception_message": str(message)}
    if isinstance(message, WaveSpeedError) and message.kind:
        info["ws_kind"] = message.kind  # #155: the UI shows a readable zh/en message for this kind
        if message.charged is not None:
            info["ws_charged"] = message.charged  # #174: 「可能已扣费约 $…」
        if message.kind in ("timeout", "noOutput"):
            info["ws_task_id"] = task  # #712: the UI shows the task id for feedback / refunds
    job = _jobs.get(task)
    if job and job.get("fallback_blocked"):
        info["fallback_blocked"] = True
    if job and job.get("model"):
        charged = message.charged if isinstance(message, WaveSpeedError) else None
        gen_ledger.record_failure(task, "wavespeed", job["model"], str(message), kind=info.get("ws_kind") or "failed",
                                  cost_usd=charged, feature=job.get("feature") or "")
    if job:
        job["done"] = True
        job["result"] = _history(task, "failed", [["execution_error", info]], {})
        return job["result"]
    return _history(task, "failed", [["execution_error", info]], {})


async def poll(task: str) -> dict:
    job = _jobs.get(task)
    if job is None:
        saved = gen_ledger.run(task) or {}
        job = _jobs[task] = {"started": time.time(), "next_poll": 0.0}
        cover_size = saved.get("cover_size")
        if saved.get("provider") == "wavespeed" and (
            saved.get("status") == "submitted" or (cover_size and saved.get("status") == "completed")
        ):
            # #712: a restart lost the in-memory job; resume polling with the saved request id (never resubmit)
            job.update(model=saved.get("model"), feature=saved.get("feature") or "", quoted=saved.get("quoted_usd"),
                       started=float(saved.get("submitted_at") or time.time()))
            if cover_size:
                from .image_delivery import RATIO_COVER
                job.update(size_lock=True, expect_pixels=cover_size, size_mode=RATIO_COVER)
            log.info("#712: resuming WaveSpeed task %s from the saved request id", task)
    if job.get("result"):
        return job["result"]
    job.pop("_detached", None)  # Direct lookup resumes tracking an unfinished scene.
    if job.get("group"):
        # History reads can overlap across tabs. The group owns one advancement
        # (including the next submit), independent of any one HTTP reader.
        advance = job.get("_advance")
        if advance is None or advance.done():
            advance = asyncio.create_task(_poll_group(task, job))
            job["_advance"] = advance

            def finished(tick):
                if job.get("_advance") is tick:
                    del job["_advance"]
                if not tick.cancelled() and tick.exception() is not None:
                    # The last reader might have disconnected.
                    log.error("storyboard poll failed (%s)", type(tick.exception()).__name__)

            advance.add_done_callback(finished)
        return await asyncio.shield(advance)
    if job.get("surface"):
        return await _poll_surface(task, job)
    if job.get("paste") or job.get("move"):
        return await _poll_wrapped(task, job)
    now = time.time()
    limit = _job_timeout_for(job)
    if now - job["started"] > limit:
        # Total lifetime cap (image and non-image both default to 30 min). A job already
        # submitted to WaveSpeed is never judged failed at this cap (#924): one free status
        # GET, no Flare, then keep polling so a late image can still be delivered to the canvas.
        if job.get("model") and not job.get("recovery_tried"):
            job["recovery_tried"] = True
            try:
                got = await _poll_once(task, job, now)
                if job.get("result"):
                    return got
            except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError, OSError, _Transient) as e:
                log.warning("#873: final status check for prediction %s failed (%s)", task, type(e).__name__)
        if job.get("result"):
            return job["result"]
        # Still running / unresolved at the cap: do not fail; block Flare; keep fetching.
        job["fallback_blocked"] = True
        if not job.get("past_cap_logged"):
            job["past_cap_logged"] = True
            log.warning(
                "#873: prediction %s reached timeout=%ss (feature=%s) while unresolved; "
                "keep polling, no Flare; reconcile this id",
                task, int(limit), job.get("feature") or "",
            )
    if now < job["next_poll"]:
        return _history(task, "processing", [], {})
    job["next_poll"] = now + POLL_MIN
    try:
        return await _poll_once(task, job, now)
    except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError, OSError) as e:
        # result GET is free: a network blip only delays the next check, never resubmits
        return _backoff(task, job, now, type(e).__name__)
    except _Transient as e:
        return _backoff(task, job, now, str(e))


class _Transient(Exception):
    """Retryable result/download failure (5xx)."""


def _backoff(task: str, job: dict, now: float, reason: str) -> dict:
    n = job.get("errors", 0)
    job["errors"] = n + 1
    job["next_poll"] = now + min(max(POLL_MIN, 0.01) * 2 ** n, POLL_MAX_BACKOFF)
    log.warning("WaveSpeed poll for %s hit a transient error (%s), retry #%d", task, reason, n + 1)
    return _history(task, "processing", [], {})


def _ref_bytes(ref: dict) -> bytes:
    path = os.path.join(os.path.abspath(folder_paths.get_output_directory()), str(ref.get("subfolder") or ""), str(ref.get("filename") or ""))
    try:
        return _read(path)
    except OSError:
        return b""


def _audit_cover_delivery(ref: dict, data: bytes, requested: tuple[int, int]) -> dict:
    from .image_delivery import audit_cover_file

    root, ext = os.path.splitext(ref["filename"])
    ext = ext.lower()
    if ext not in {".jpg", ".jpeg", ".webp", ".png"}:
        ext = ".png"
    save_format = {".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}.get(ext, "PNG")
    audit = audit_cover_file(data, requested, save_format=save_format)
    fitted = audit.pop("fitted", None)
    if fitted is not None:
        original = {key: ref[key] for key in ("filename", "subfolder", "type")}
        filename = f"{root}.fitted{ext}"
        path = os.path.join(os.path.abspath(folder_paths.get_output_directory()), ref["subfolder"], filename)
        try:
            _write(path, fitted)
        except OSError as exc:
            log.warning("Could not save fitted WaveSpeed output (%s); using paid original", type(exc).__name__)
            notice = {
                "kind": "size",
                "zh": "未能保存尺寸适配成片，已按原图交付。",
                "en": "The fitted image could not be saved. Delivered as generated.",
            }
            audit.pop("crop_px", None)
            return {**audit, "match": False, "delivered": audit["provider_output"], "notice": notice,
                    "error": f"{notice['zh']} / {notice['en']}"}
        ref["filename"] = filename
        ref["metadata"] = {"original": original, "provider_output": audit["provider_output"], "crop_px": audit["crop_px"]}
    return audit


def _audit_locked_files(job: dict, refs: list) -> dict | None:
    """After the provider file is on disk, compare its pixels with the locked size.

    None means this job did not lock a size. A mismatch or unreadable file is a
    failure dict. An opted-in cover can produce a fitted file beside the original.
    """
    if not job.get("size_lock"):
        return None
    from .image_delivery import RATIO_COVER
    from .skill_size import audit_file, size_notice, size_reject

    expect = job.get("expect_pixels")
    if not (isinstance(expect, (list, tuple)) and len(expect) == 2 and int(expect[0]) > 0 and int(expect[1]) > 0):
        n = size_notice(None, None)
        return {"match": False, "requested": None, "provider_output": None, "delivered": None, "read_error": True,
                "error": f"{n['zh']} / {n['en']}",
                "notice": n}
    requested = (int(expect[0]), int(expect[1]))
    mode = str(job.get("size_mode") or "")
    measured = None
    for ref in refs:
        data = _ref_bytes(ref) if isinstance(ref, dict) else b""
        audit = _audit_cover_delivery(ref, data, requested) if mode == RATIO_COVER and isinstance(ref, dict) else audit_file(data, requested, mode)
        if isinstance(ref, dict) and audit.get("delivered"):
            if mode == RATIO_COVER:
                ref["metadata"] = {**ref.get("metadata", {}), **audit["delivered"]}
            else:
                ref["metadata"] = audit["provider_output"]
        if not audit["match"]:
            return audit
        measured = audit
    if measured is None:
        return {"match": False, "requested": {"width": requested[0], "height": requested[1]},
                "provider_output": None, "delivered": None, "read_error": True, "error": size_reject(requested, None),
                "notice": size_notice(requested, None, mode)}
    return measured


async def _poll_once(task: str, job: dict, now: float) -> dict:
    async with aiohttp.ClientSession(headers=_headers()) as session:
        async with session.get(f"{_base()}/api/v3/predictions/{task}/result") as res:
            body = await _json(res)
            if res.status == 429:
                retry = res.headers.get("Retry-After")
                job["next_poll"] = now + max(POLL_MIN, float(retry) if retry and retry.replace(".", "", 1).isdigit() else 10.0)
                return _history(task, "processing", [], {})
            if res.status == 404:
                return {}
            if res.status >= 400:
                err = _status_error(res.status, body)
                if res.status in (401, 402, 403):
                    return _fail(task, err)
                raise _Transient(f"HTTP {res.status}")
        job["errors"] = 0
        data = (body or {}).get("data") or {}
        status = data.get("status")
        if status == "timeout":
            return _fail(task, await _timeout_error(task))
        if status in FAILED_STATUSES:
            return _fail(task, _task_error(status, data))
        if status != "completed":
            return _history(task, status or "processing", [], {})
        outputs = [o for o in (data.get("outputs") or []) if isinstance(o, str) and o.startswith(("http://", "https://"))]
        if not outputs:
            # #120: text-only results (or nothing) can't be saved as files; never report an empty success
            # #712: the job ran, so it was charged: say so and record the quoted cost
            cost = job.get("quoted")
            return _fail(task, WaveSpeedError(NO_OUTPUT + (f", charged about (quoted price) ${cost:g}" if cost is not None else ""),
                                              502, kind="noOutput", charged=cost))
        # CDN URLs expire after 7 days: keep a local copy right away
        refs = [await _download(session, task, i, url) for i, url in enumerate(outputs) if isinstance(url, str)]
    # An opaque-output image that is full-frame noise is not a deliverable. The job already
    # completed, so the quoted charge stands and the caller must quote again.
    # A reviewable file is left untouched and is placed as usual.
    if job.get("opaque_output"):
        failed = completed_noise_failure(task, job, [_ref_bytes(ref) for ref in refs])
        if failed is not None:
            return failed
    # #707: check the saved pixels. A declared cover policy may also save a fitted derivative.
    # P1 hotfix (#911): the job completed, so it was charged. A failed size check never drops the
    # image: it is delivered as returned, logged, and carries a zh/en size_notice for the user.
    audit = _audit_locked_files(job, refs)
    job["done"] = True
    job["result"] = _history(task, "completed", [], {"ws": {"images": refs}})
    if audit is not None:
        entry = job["result"][f"ws:{task}"]
        entry["requested_size"] = audit.get("requested")
        entry["provider_output"] = audit.get("provider_output")
        entry["delivered_size"] = audit.get("delivered")
        entry["size_check"] = {"match": bool(audit.get("match")), "mode": audit.get("mode") or "exact",
                               **({"ratio_error_pct": audit["ratio_error_pct"]} if "ratio_error_pct" in audit else {})}
        notice = audit.get("notice") if not audit.get("match") else None
        if notice:
            entry["size_notice"] = notice
            log.warning("P1 size check failed for charged task %s (model=%s, requested=%s, provider=%s, mode=%s); "
                        "delivered as returned: %s", task, job.get("model"), audit.get("requested"),
                        audit.get("provider_output"), audit.get("mode") or "exact", audit.get("error"))
    if job.get("model"):
        gen_ledger.mark_succeeded(task, len(refs))
    log.info("WaveSpeed task %s completed (%d output%s)", task, len(refs), "" if len(refs) == 1 else "s")
    return job["result"]


FAILED_STATUSES = ("failed", "cancelled", "timeout", "deleted")
TEXT_KEYS = ("text", "transcription", "caption", "result", "output", "content")
NO_OUTPUT = "WaveSpeed task finished without output"
NO_TEXT = "WaveSpeed task finished without text"


async def _quoted(model: str, inputs: dict) -> float | None:
    """Free price quote for the ledger; None when unknown (never invented)."""
    try:
        price, _ = await quote(model, dict(inputs or {}))
    except Exception:  # noqa: BLE001
        return None
    return None if price is None else round(float(price), 6)


NO_TASK_ID = "WaveSpeed did not return a request id, so the result cannot be fetched"


async def _no_task_id(model: str, feature: str, inputs: dict, reason: str) -> "WaveSpeedError":
    """#712: submit sent but no request id: recorded as a failure with the quoted cost, shown to the user."""
    cost = await _quoted(model, inputs)
    gen_ledger.record_failure(None, "wavespeed", model, reason, kind="noTaskId", cost_usd=cost,
                              feature=feature, possibly_billed=True)
    charge = f"may have been charged about (quoted price) ${cost:g}" if cost is not None else "may have been charged"
    msg = f"{NO_TASK_ID} ({reason}); {charge}"
    return WaveSpeedError(msg, 502, kind="noTaskId", charged=cost)


async def _timeout_error(task: str) -> "WaveSpeedError":
    """#120: a timed-out task may still be billed; say how much (free price quote) instead of 'please retry'."""
    job = _jobs.get(task) or {}
    price = None
    if job.get("model"):
        try:
            price, _ = await quote(job["model"], dict(job.get("inputs") or {}))
        except Exception:  # noqa: BLE001 - the message is still useful without a price
            price = None
    if price is None and job.get("model"):
        price = job.get("quoted")
    if price is None:
        return WaveSpeedError("WaveSpeed task timed out", 504, kind="timeout")
    amount = round(float(price), 6)
    return WaveSpeedError(f"WaveSpeed task timed out, may have been charged about (quoted price) ${amount:g}", 504, kind="timeout", charged=amount)


def text_of(value) -> str:
    """Text from one text-model output: a plain string, a JSON string, or an object with a text-like field."""
    if isinstance(value, str):
        v = value.strip()
        if v[:1] in "{[":
            try:
                return text_of(json.loads(v))
            except ValueError:
                return v
        return v
    if isinstance(value, list):
        return "\n".join(t for t in (text_of(x) for x in value) if t)
    if isinstance(value, dict):
        for k in TEXT_KEYS:
            if value.get(k):
                return text_of(value[k])
        if isinstance(value.get("segments"), list):
            return " ".join(t for t in (text_of(x) for x in value["segments"]) if t)
    return ""


async def run_text(inputs: dict) -> str:
    """Text models (whisper transcribe, image captioner): outputs may be text, JSON objects or text-file URLs."""
    parts = []
    for out in await run_raw(inputs):
        if isinstance(out, str) and out.startswith(("http://", "https://")):
            out = await fetch_text(out)
        parts.append(text_of(out))
    text = "\n".join(p for p in parts if p)
    if not text:
        raise WaveSpeedError(NO_TEXT, 502)
    return text


async def run_raw(inputs: dict, timeout: float = 120.0) -> list:
    """Submit and wait for a small job whose outputs are read directly (e.g. OCR text), not downloaded."""
    task = await submit(inputs)
    deadline = time.time() + timeout
    try:
        async with aiohttp.ClientSession(headers=_headers()) as session:
            while time.time() < deadline:
                await asyncio.sleep(max(POLL_MIN, 0.01))
                try:
                    async with session.get(f"{_base()}/api/v3/predictions/{task}/result") as res:
                        body = await _json(res)
                        if res.status == 429 or res.status >= 500:
                            continue
                        if res.status >= 400:
                            raise _status_error(res.status, body)
                except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError):
                    continue  # free result GET: retry until the deadline, never resubmit
                data = (body or {}).get("data") or {}
                status = data.get("status")
                if status == "timeout":
                    raise await _timeout_error(task)
                if status in FAILED_STATUSES:
                    raise _task_error(status, data)
                if status == "completed":
                    outs = [o for o in (data.get("outputs") or []) if o not in (None, "", [], {})]
                    if not outs:
                        # some text models put the result next to outputs instead of inside it
                        outs = [data[k] for k in TEXT_KEYS if isinstance(data.get(k), (str, dict, list)) and data.get(k)]
                    if not outs:
                        cost = (_jobs.get(task) or {}).get("quoted")
                        raise WaveSpeedError(NO_OUTPUT, 502, kind="noOutput", charged=cost)
                    gen_ledger.mark_succeeded(task, len(outs))
                    return outs
        raise await _timeout_error(task)
    except WaveSpeedError as e:
        e.task_id = e.task_id or task  # #715: submit returned an id -> timeout/noOutput error bodies carry it
        job = _jobs.get(task) or {}
        gen_ledger.record_failure(task, "wavespeed", job.get("model") or "", str(e), kind=e.kind or "failed",
                                  cost_usd=e.charged, feature=job.get("feature") or "")  # #712
        raise
    finally:
        if task in _jobs:
            _jobs[task]["done"] = True


async def fetch_text(url: str) -> str:
    async with aiohttp.ClientSession() as session, session.get(url) as res:
        if res.status >= 400:
            raise WaveSpeedError(f"downloading WaveSpeed output failed ({res.status})")
        return await res.text()


def _respond_error(e: WaveSpeedError) -> web.Response:
    body: dict = {"message": str(e)}
    if e.kind:
        body["kind"] = e.kind
    if e.charged is not None:
        body["charged_usd"] = e.charged  # #174
    if getattr(e, "task_id", None) and e.kind in ("timeout", "noOutput"):
        body["task_id"] = e.task_id  # #712
    if e.confirm is not None:
        body["confirm_usd"] = e.confirm
        if e.seg_splits is not None:
            body["seg_splits"] = e.seg_splits
            body["seg_capped"] = e.seg_capped
        if e.estimate:
            body["estimate"] = True
        if e.tier:
            body["tier"] = e.tier
        if e.gif_note:
            body["gif_note"] = e.gif_note
        if e.model:
            body["model"] = e.model
        if e.gif:
            body["gif"] = e.gif
        if getattr(e, "model_choice", None):
            body["model_choice"] = e.model_choice
    elif e.unpriced:
        body["confirm_usd"] = None
        body["unpriced"] = True
        if e.tier:
            body["tier"] = e.tier
        if e.gif_note:
            body["gif_note"] = e.gif_note
        if e.model:
            body["model"] = e.model
        if getattr(e, "model_choice", None):
            body["model_choice"] = e.model_choice
        if e.gif:
            body["gif"] = e.gif
    issued = getattr(e, "confirm_token", None)
    if isinstance(issued, str) and issued:
        body["confirm_token"] = issued
    return web.json_response({"error": body}, status=e.status)



async def _record_submit_usage(task: str, model: str, feature: str, inputs: dict) -> None:
    """#498: persist submit-quote USD into agent_usage_events for the Usage modal.

    Only records an exact WaveSpeed price quote (source == "quote", amount > 0).
    Estimates, unpriced tiers, failures, and zeros are skipped — never invented.
    Metering must never fail the run itself.
    """
    try:
        price, source = await quote(model, inputs)
        if feature == "structure_control" and price is not None:
            extra = await _steps_price(inputs)
            if extra is None:
                return
            price = round(float(price) + float(extra), 6)
        if source != "quote" or price is None or float(price) <= 0:
            return
        from .providers import ensure_run_store
        ensure_run_store().add_usage_event(
            run_id=f"ws:{task}",
            kind="paid_call",
            tool=str(feature or "wavespeed_run"),
            amount_usd=float(price),
            reason=str(model),
            status="done",
            call_id=f"ws:{task}",
        )
    except Exception:  # noqa: BLE001 — ledger is best-effort
        log.exception("#498: usage log failed for task %s", task)


@routes.post("/comfyart/wavespeed/run")
async def wavespeed_run(request: web.Request) -> web.Response:
    inputs = (await json_body(request)).get("inputs")
    if not isinstance(inputs, dict):
        return error("inputs must be an object", 400)
    from ._common import request_user
    from .provider_admin import bind_confirm_user, reset_confirm_user
    user_token = bind_confirm_user(request_user(request))
    try:
        task = await submit(inputs)
    except WaveSpeedError as e:
        return _respond_error(e)
    except aiohttp.ClientError as e:
        return _respond_error(WaveSpeedError(f"could not reach WaveSpeed: {e}", kind="network"))
    finally:
        reset_confirm_user(user_token)
    return web.json_response({"prompt_id": f"ws:{task}"})


@routes.post("/comfyart/wavespeed/control_preview")
async def wavespeed_control_preview(request: web.Request) -> web.Response:
    inputs = (await json_body(request)).get("inputs")
    if not isinstance(inputs, dict):
        return error("inputs must be an object", 400)
    try:
        return web.Response(body=await control_preview(inputs), content_type="image/png")
    except WaveSpeedError as e:
        return _respond_error(e)
    except aiohttp.ClientError as e:
        return _respond_error(WaveSpeedError(f"could not reach WaveSpeed: {e}", kind="network"))


@routes.post("/comfyart/wavespeed/estimate")
async def wavespeed_estimate(request: web.Request) -> web.Response:
    inputs = (await json_body(request)).get("inputs")
    if not isinstance(inputs, dict):
        return error("inputs must be an object", 400)
    try:
        return web.json_response(await estimate(inputs))
    except WaveSpeedError as e:
        return _respond_error(e)


@routes.get("/comfyart/wavespeed/confirm")
async def wavespeed_confirm_get(_request: web.Request) -> web.Response:
    # #397: settings + clients read integer credits; USD stays in backend logs / estimate.price only.
    return web.json_response({"confirm_credits": confirm_credits()})


@routes.put("/comfyart/wavespeed/confirm")
async def wavespeed_confirm_put(request: web.Request) -> web.Response:
    body = await json_body(request)
    if "confirm_credits" in body:
        v = body.get("confirm_credits")
        if not valid_confirm_credits(v):
            return error(
                f"confirm_credits must be an integer from 0 to {CONFIRM_CREDITS_MAX} (0 = always confirm)",
                400,
            )
        credits = int(v)
    elif "confirm_usd" in body:
        # brief back-compat: accept legacy USD writes and store as credits
        v = body.get("confirm_usd")
        if not valid_confirm_usd(v):
            return error("confirm_usd must be a number from 0 to 1000 (0 = always confirm)", 400)
        from ..bot.run_budget import ui_credits
        credits = ui_credits(float(v))
    else:
        return error(
            f"confirm_credits must be an integer from 0 to {CONFIRM_CREDITS_MAX} (0 = always confirm)",
            400,
        )
    path = app_path(PREFS_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"confirm_credits": credits}, f)
    return web.json_response({"confirm_credits": credits})


@routes.get("/comfyart/wavespeed/history/{task}")
async def wavespeed_history(request: web.Request) -> web.Response:
    try:
        return web.json_response(await poll(request.match_info["task"]))
    except WaveSpeedError as e:
        return _respond_error(e)
    except (TimeoutError, aiohttp.ClientError):
        return web.json_response(_history(request.match_info["task"], "processing", [], {}))


@routes.post("/comfyart/wavespeed/cancel/{task}")
async def wavespeed_cancel(request: web.Request) -> web.Response:
    """#408: WaveSpeed has no cancel API — stop tracking so the slot frees, record an interrupted
    history (with quoted fee when known) so resume/wait settle as 「已停止」 instead of hanging."""
    task = request.match_info["task"]
    job = _jobs.get(task)
    charged = None
    if job and not job.get("result"):
        if job.get("model"):
            try:
                price, _ = await quote(job["model"], dict(job.get("inputs") or {}))
                if price is not None:
                    charged = round(float(price), 6)
            except Exception:  # noqa: BLE001 — fee line is best-effort; stop must still settle
                charged = None
        info: dict = {
            "exception_message": (
                f"WaveSpeed task stopped, may have been charged about (quoted price) ${charged:g}"
                if charged is not None else "WaveSpeed task stopped"
            ),
        }
        if charged is not None:
            info["ws_charged"] = charged
        job["done"] = True
        job["result"] = _history(task, "failed", [["execution_interrupted", info]], {})
        _detach_scene(job)
    elif job:
        job["done"] = True
    body: dict = {}
    if charged is not None:
        body["charged_usd"] = charged
    return web.json_response(body)


@routes.post("/comfyart/wavespeed/unload")
async def wavespeed_unload(request: web.Request) -> web.Response:
    """#408 (upstream 515d36e 「卸载模型」): no local models to unload; drop the loaded model list and the price
    table so both are fetched again on next use. Free: nothing is sent to WaveSpeed here."""
    models = len(_catalog.get("models") or {})
    prices = len(_quotes)
    _catalog["models"] = {}
    _catalog["at"] = 0.0
    _catalog.pop("stale", None)
    _quotes.clear()
    return web.json_response({"models": models, "prices": prices})


@routes.post("/comfyart/cache/clear")
async def clear_cache(request: web.Request) -> web.Response:
    """#408 (upstream 515d36e 「清缓存」): local generation cache (reference maps, seg masks, upload URLs) and the
    thumbnail files. Generated images and videos are never touched."""
    entries = len(_map_cache) + len(_seg_cats) + len(_seg_masks) + len(_uploaded)
    for c in (_map_cache, _seg_cats, _seg_masks, _uploaded):
        c.clear()
    thumbs = 0
    folder = app_path("thumbs")
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                try:
                    os.remove(path)
                    thumbs += 1
                except OSError:
                    pass
    return web.json_response({"entries": entries, "thumbs": thumbs})


@routes.post("/comfyart/wavespeed/transcribe")
async def wavespeed_transcribe(request: web.Request) -> web.Response:
    body = await json_body(request)
    src = body.get("src")
    if not isinstance(src, str) or not src:
        return error("src must be a /api/view URL", 400)
    seconds = media_seconds(body)  # #185: audio length read by the page, prices the job (not sent to WaveSpeed)
    try:
        text = await run_text({"feature": "transcribe", "audio": src, **({"duration": seconds} if seconds else {})})
    except WaveSpeedError as e:
        return _respond_error(e)
    except ValueError as e:
        return error(str(e), 404)
    return web.json_response({"text": text})


@routes.post("/comfyart/wavespeed/caption")
async def wavespeed_caption(request: web.Request) -> web.Response:
    src = (await json_body(request)).get("src")
    if not isinstance(src, str) or not src:
        return error("src must be a /api/view URL", 400)
    try:
        text = await run_text({"feature": "caption", "image": src})
    except WaveSpeedError as e:
        return _respond_error(e)
    except ValueError as e:
        return error(str(e), 404)
    return web.json_response({"text": text})


@routes.post("/comfyart/wavespeed/custom/check")
async def wavespeed_custom_check(request: web.Request) -> web.Response:
    body = await json_body(request)
    try:
        meta = await catalog()
    except WaveSpeedError as e:
        return _respond_error(e)
    return web.json_response(check_custom(body.get("spec") or {}, list(body.get("required") or []), list(body.get("optional") or []), meta))


@routes.get("/comfyart/wavespeed/models")
async def wavespeed_models(request: web.Request) -> web.Response:
    return web.json_response({"enabled": has_key(), "stale": bool(_catalog.get("stale")), "features": await grouped_models(request.query.get("refresh") == "1")})


async def fetch_balance(key: str) -> float:
    """Free GET /api/v3/balance. Raises WaveSpeedError: 401 invalid key, 503 network, other codes as-is."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.get(f"{_base()}/api/v3/balance", headers={"Authorization": f"Bearer {key}"}) as res:
                body = await _json(res)
                if res.status in (401, 403):
                    raise WaveSpeedError("WaveSpeed rejected the API key", 401)
                if res.status != 200 or not isinstance(body, dict) or body.get("code") not in (None, 200):
                    raise _status_error(res.status if res.status != 200 else 502, body)
                balance = (body.get("data") or {}).get("balance")
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
        raise WaveSpeedError(f"could not reach WaveSpeed ({type(e).__name__})", 503) from e
    if not isinstance(balance, (int, float)):
        raise WaveSpeedError("WaveSpeed returned no balance", 502)
    return float(balance)


def _key_status(balance: float | None = None, err: str | None = None) -> dict:
    key, source = key_source()
    out: dict = {"configured": bool(key), "source": source, "last4": key[-4:] if len(key) >= 8 else "", "balance": balance}
    if err:
        out["error"] = err
    return out


def _reason(e: WaveSpeedError) -> str:
    return {401: "invalid", 503: "network"}.get(e.status, "error")



@routes.get("/comfyart/usage")
async def usage_list(request: web.Request) -> web.Response:
    """#498: local submit-quote ledger for the Usage modal (10/page, time desc).

    The default keeps the existing positive, completed paid-call export.
    Clients can opt into unknown billing rows with include_unknown=1.
    """
    try:
        page = max(1, int(request.query.get("page") or 1))
    except ValueError:
        page = 1
    try:
        page_size = min(50, max(1, int(request.query.get("page_size") or 10)))
    except ValueError:
        page_size = 10
    from ..bot.run_budget import LOCAL_OWNER_ID
    from .providers import ensure_run_store
    include_unknown = request.query.get("include_unknown") == "1"
    rows = ensure_run_store().list_usage_events(owner_id=LOCAL_OWNER_ID)
    items = []
    for e in rows:
        if e.get("kind") != "paid_call":
            continue
        amount = e.get("amount_usd")
        unknown = e.get("status") == "unknown"
        if unknown:
            if not include_unknown:
                continue
        elif (e.get("status") != "done" or not isinstance(amount, (int, float))
              or isinstance(amount, bool) or float(amount) <= 0):
            continue
        item = {
            "id": e.get("id"),
            "detail": (e.get("reason") or e.get("tool") or "").strip() or (e.get("tool") or ""),
            "tool": e.get("tool") or "",
            "amount_usd": None if unknown else float(amount),
            "created_at": e.get("created_at") or 0,
        }
        if unknown:
            item["status"] = "unknown"
        items.append(item)
    items.sort(key=lambda r: r["created_at"], reverse=True)
    total = len(items)
    start = (page - 1) * page_size
    return web.json_response({
        "items": items[start:start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
    })


@routes.get("/comfyart/wavespeed/key")
async def wavespeed_key_status(request: web.Request) -> web.Response:
    """Key status for Settings and the top bar: never the key itself, only source + last 4 + balance."""
    key = key_source()[0]
    if not key or request.query.get("balance") == "0":
        return web.json_response(_key_status())
    try:
        return web.json_response(_key_status(await fetch_balance(key)))
    except WaveSpeedError as e:
        return web.json_response(_key_status(err=_reason(e)))


@routes.put("/comfyart/wavespeed/key")
async def wavespeed_key_save(request: web.Request) -> web.Response:
    if key_source()[1] == "env":
        return error("the key comes from WAVESPEED_API_KEY and can't be changed here", 409)
    key = str((await json_body(request)).get("key") or "").strip()
    if not key or len(key) > 512 or any(c.isspace() for c in key):
        return error("enter a WaveSpeed API key", 400)
    try:
        balance = await fetch_balance(key)
    except WaveSpeedError as e:
        # invalid or unreachable keys are not saved; the reason drives the message in Settings
        return web.json_response({"error": {"message": str(e), "reason": _reason(e)}}, status=e.status)
    _save_key(key)
    log.info("[ComfyArt] WaveSpeed key saved in settings")
    return web.json_response(_key_status(balance))


@routes.delete("/comfyart/wavespeed/key")
async def wavespeed_key_delete(_request: web.Request) -> web.Response:
    _delete_key()
    return web.json_response(_key_status())


def check_key_at_startup() -> None:
    """Validate the key once with the free /balance endpoint and log pass/fail (never the key itself)."""
    key = key_source()[0]
    if not key:
        log.warning("[ComfyArt] no WaveSpeed key (Settings or WAVESPEED_API_KEY): cloud generation is disabled")
        return

    def run() -> None:
        req = urllib.request.Request(f"{_base()}/api/v3/balance", headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                ok = res.status == 200
        except Exception as e:  # noqa: BLE001 - only log the outcome
            code = getattr(e, "code", None)
            log.warning("[ComfyArt] WaveSpeed key check failed%s", f" (HTTP {code})" if code else f": {type(e).__name__}")
            return
        log.info("[ComfyArt] WaveSpeed key check %s", "passed" if ok else "failed")

    threading.Thread(target=run, name="wavespeed-key-check", daemon=True).start()


if not os.environ.get("COMFYART_SKIP_KEY_CHECK"):
    check_key_at_startup()
