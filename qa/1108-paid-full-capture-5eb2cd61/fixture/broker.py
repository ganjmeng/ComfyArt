"""Forward official planner and read-only supplier requests from the isolated local application."""

from email import policy
from email.parser import BytesParser
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from secrets import compare_digest, token_urlsafe
import shlex
import sys
from threading import Lock
from urllib.parse import urlsplit
import urllib.error
import urllib.request

from planner_boundary import inspect_planner_images

OUTPUT = Path(sys.argv[1])
STORE = Path(sys.argv[2])
assert STORE.stat().st_mode & 0o077 == 0 and STORE.stat().st_uid == os.getuid()
KEYS = {}
for line in STORE.read_text().splitlines():
    name, delimiter, value = line.removeprefix("export ").partition("=")
    if delimiter and name.strip() in {"DEEPSEEK_API_KEY", "WAVESPEED_API_KEY"}:
        [KEYS[name.strip()]] = shlex.split(value, comments=True)
assert all(KEYS.get(name) for name in ("DEEPSEEK_API_KEY", "WAVESPEED_API_KEY"))
GRANT = token_urlsafe(24)
PAID = os.environ.get("PORTRAIT_PROBE_PAID") == "yes"
FULL_CAPTURE = json.loads(Path(sys.argv[3]).read_text()).get("capture") == "full"
TIER = "4k" if FULL_CAPTURE else "2k"
SHOT = "full_capture" if FULL_CAPTURE else "three_quarter"

ORIGINS = {"deepseek": "https://api.deepseek.com", "wavespeed": "https://api.wavespeed.ai"}
PATHS = {
    "deepseek": {("GET", "/models"), ("GET", "/v1/models"),
                 ("POST", "/chat/completions"), ("POST", "/v1/chat/completions")},
    "wavespeed": {("GET", "/api/v3/models"), ("GET", "/api/v3/balance"), ("POST", "/api/v3/model/price")},
}
MODEL = "openai/gpt-image-2.6-sunburst/edit"
SUBMIT = "/api/v3/" + MODEL
UPLOAD = "/api/v3/media/upload/binary"
FILES_HOST = "d2h7xmz5gqybh9.cloudfront.net"
MEDIA_LOCK = Lock()
MEDIA = {"upload_url": None, "task": None, "output_url": None}


def write_json(name, body):
    path = OUTPUT / name
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def provider_event(metadata):
    with (OUTPUT / "provider-requests.jsonl").open("a") as stream:
        stream.write(json.dumps(metadata, ensure_ascii=False) + "\n")

USAGE_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def packet_usage(body, mime):
    packets = [line[6:] for line in body.splitlines() if line.startswith(b"data: ") and line[6:] != b"[DONE]"] if "text/event-stream" in mime else [body]
    for part in reversed(packets):
        try:
            packet = json.loads(part)
        except ValueError:
            continue
        usage = packet.get("usage") if isinstance(packet, dict) else None
        if isinstance(usage, dict):
            return {field: usage[field] for field in USAGE_FIELDS if type(usage.get(field)) is int}
    return None


class Broker(BaseHTTPRequestHandler):
    planner_posts = 0
    planner_lock = Lock()

    def do_POST(self):
        self.forward()

    def do_GET(self):
        self.forward()

    def forward(self):
        provider, _, path = self.path.lstrip("/").partition("/")
        path = "/" + path
        if not compare_digest(self.headers.get("X-Probe-Grant", ""), GRANT):
            self.send_error(403)
            return
        if PAID and provider == "wavespeed" and self.is_media_path(path):
            self.handle_media(path)
            return
        if (self.command, path) not in PATHS.get(provider, ()):
            self.send_error(403)
            return
        raw = None
        metadata = {"provider": provider, "method": self.command, "path": path}
        if self.command == "POST":
            length = int(self.headers.get("Content-Length") or "0")
            if not 0 < length < 512 * 1024:
                self.send_error(413)
                return
            raw = self.rfile.read(length)
            body = json.loads(raw)
            if provider == "deepseek":
                try:
                    allowed = json.loads((OUTPUT / "frozen-planner-images.json").read_text())["allowed_inline_sha256"]
                    sent, authorized = inspect_planner_images(body.get("messages"), allowed)
                except (OSError, TypeError, ValueError):
                    self.send_error(403)
                    return
                with self.planner_lock:
                    if body.get("model") != "deepseek-flash" or not authorized or self.planner_posts >= 14:
                        with (OUTPUT / "blocked-provider-requests.jsonl").open("a") as stream:
                            stream.write(json.dumps({**metadata, "reason": "planner model, image or call-count mismatch", "image_sha256": sent}) + "\n")
                        self.send_error(403)
                        return
                    type(self).planner_posts += 1
                metadata.update(model=body["model"], image_sha256=sent)
            else:
                params = body.get("input") or {}
                if body.get("model_id") != MODEL or set(body) != {"model_id", "input"} or (
                    params.get("aspect_ratio"), params.get("resolution"), params.get("images")
                ) != ("3:4", TIER, ["ref-1"]):
                    self.send_error(403)
                    return
                if any(key in params for key in ("prompt", "image", "mask_image")):
                    self.send_error(403)
                    return
                metadata.update(model=MODEL, aspect_ratio=params["aspect_ratio"], resolution=params["resolution"], ref_count=1, quality=params.get("quality"))
        token = KEYS["DEEPSEEK_API_KEY" if provider == "deepseek" else "WAVESPEED_API_KEY"]
        request = urllib.request.Request(
            ORIGINS[provider] + path, data=raw, method=self.command,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            response = OPENER.open(request, timeout=55)
        except urllib.error.HTTPError as error:
            response = error
        except OSError:
            self.send_error(502)
            return
        with response:
            size_limit = 64 * 1024 * 1024
            result = response.read(size_limit + 1)
            mime, status = response.headers.get("Content-Type", "application/json"), response.status
        if len(result) > size_limit:
            self.send_error(502)
            return
        metadata["http"] = status
        if status == 200 and self.command == "POST":
            if provider == "deepseek":
                metadata["usage"] = packet_usage(result, mime)
            else:
                data = (json.loads(result).get("data") or {})
                metadata["usd"] = data.get("discounted_price", data.get("price"))
        if status == 200 and path == "/api/v3/balance":
            metadata["balance_usd"] = (json.loads(result).get("data") or {}).get("balance")
        provider_event(metadata)
        self.reply(status, mime, result)

    def is_media_path(self, path):
        task = MEDIA["task"]
        return ((self.command == "POST" and path in (UPLOAD, SUBMIT))
                or (self.command == "GET" and path in ("/approved-output", f"/api/v3/predictions/{task}/result")
                    and bool(task)))

    def handle_media(self, path):
        try:
            approval = json.loads((OUTPUT / "approved-native-row.json").read_text())
        except (OSError, ValueError):
            self.send_error(403)
            return
        if (approval.get("selected") != ["start"] or approval.get("model") != MODEL or approval.get("shot") != SHOT
                or (FULL_CAPTURE and approval.get("quoted_usd") != 0.1755)):
            self.send_error(403)
            return
        with MEDIA_LOCK:
            self.media_request(path, approval)

    def media_request(self, path, approval):
        raw = None
        url = ORIGINS["wavespeed"] + path
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + KEYS["WAVESPEED_API_KEY"]}
        metadata = {"provider": "wavespeed", "method": self.command, "path": path}
        if path == UPLOAD:
            if (OUTPUT / "media-upload-attempt.json").exists():
                self.send_error(409)
                return
            length = int(self.headers.get("Content-Length") or "0")
            content_type = self.headers.get("Content-Type", "")
            if not 0 < length < 12 * 1024 * 1024 or not content_type.startswith("multipart/form-data;"):
                self.send_error(413)
                return
            raw = self.rfile.read(length)
            parsed = BytesParser(policy=policy.default).parsebytes(
                ("Content-Type: " + content_type + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + raw
            )
            files = [part.get_payload(decode=True) for part in parsed.iter_parts() if part.get_param("name", header="content-disposition") == "file"]
            if len(files) != 1 or sha256(files[0]).hexdigest() != approval["source_sha256"]:
                self.send_error(403)
                return
            headers["Content-Type"] = content_type
            metadata.update(kind="media_upload", source_sha256=approval["source_sha256"], bytes=len(files[0]))
            write_json("media-upload-attempt.json", metadata)
        elif path == SUBMIT:
            if (OUTPUT / "media-generation-attempt.json").exists():
                self.send_error(409)
                return
            length = int(self.headers.get("Content-Length") or "0")
            if not 0 < length < 128 * 1024:
                self.send_error(413)
                return
            raw = self.rfile.read(length)
            job = json.loads(raw)
            candidate_prompt = sha256(str(job.get("prompt", "")).encode()).hexdigest()
            checks = {
                "exact_upload": bool(MEDIA["upload_url"] and job.get("images") == [MEDIA["upload_url"]]),
                "single_image": all(type(job[key]) is int and job[key] == 1 for key in ("count", "n", "num_images") if key in job),
                "no_other_media": not any(job.get(key) for key in ("image", "mask_image", "video", "video_url", "audio")),
                "same_resolution": (job.get("aspect_ratio"), job.get("resolution")) == ("3:4", TIER),
                "same_quality": not FULL_CAPTURE or job.get("quality") in (None, "medium"),
                "same_prompt": candidate_prompt == approval["prompt_sha256"],
            }
            if not all(checks.values()):
                write_json("refused-media-scope.json", {
                    "checks": checks, "prompt_sha256": candidate_prompt,
                    "aspect_ratio": job.get("aspect_ratio"), "resolution": job.get("resolution"),
                    "quality": job.get("quality"), "fields": sorted(job),
                })
                self.send_error(403)
                return
            metadata.update(kind="generation_submit", model=MODEL, source_sha256=approval["source_sha256"],
                            prompt_sha256=approval["prompt_sha256"], aspect_ratio="3:4", resolution=TIER, quality=job.get("quality"))
            write_json("media-generation-attempt.json", metadata)
        elif path == "/approved-output":
            if not MEDIA["output_url"]:
                self.send_error(404)
                return
            url = MEDIA["output_url"]
            headers = {}
            metadata.update(kind="original_download", task=MEDIA["task"])
        else:
            metadata.update(kind="poll", task=MEDIA["task"])
        request = urllib.request.Request(url, data=raw, method=self.command, headers=headers)
        try:
            response = OPENER.open(request, timeout=65)
        except urllib.error.HTTPError as error:
            response = error
        except OSError:
            metadata["http"] = 502
            provider_event(metadata)
            self.send_error(502)
            return
        with response:
            result = response.read(21 * 1024 * 1024)
            mime, status = response.headers.get("Content-Type", "application/json"), response.status
        if len(result) >= 21 * 1024 * 1024:
            self.send_error(502)
            return
        metadata["http"] = status
        if status in (200, 201, 202):
            if path == "/approved-output":
                if not mime.startswith("image/"):
                    self.send_error(502)
                    return
                original = OUTPUT / "provider-original.bin"
                if not original.exists():
                    original.write_bytes(result)
                if original.read_bytes() != result:
                    self.send_error(409)
                    return
                metadata.update(sha256=sha256(result).hexdigest(), bytes=len(result))
                write_json("provider-original-receipt.json", metadata)
            else:
                data = json.loads(result).get("data") or {}
                if path == UPLOAD:
                    MEDIA["upload_url"] = data.get("download_url")
                elif path == SUBMIT:
                    task = data.get("id")
                    if isinstance(task, str) and task and all(char.isalnum() or char in "-_" for char in task):
                        MEDIA["task"] = task
                        metadata["task"] = task
                        write_json("provider-task.json", metadata)
                else:
                    metadata["status"] = data.get("status")
                    outputs = data.get("outputs") or []
                    if data.get("id") == MEDIA["task"] and data.get("status") == "completed" and len(outputs) == 1:
                        candidate = urlsplit(outputs[0])
                        if candidate.scheme == "https" and candidate.netloc == FILES_HOST:
                            MEDIA["output_url"] = outputs[0]
                            write_json("provider-output-reference.json", {"task": MEDIA["task"], "output_sha256": sha256(outputs[0].encode()).hexdigest()})
        provider_event(metadata)
        self.reply(status, mime, result)

    def reply(self, status, mime, result):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(result)))
        self.end_headers()
        try:
            self.wfile.write(result)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Broker)
(OUTPUT / "broker.sock-info").write_text(f"{server.server_port} {GRANT}\n")
server.serve_forever()
