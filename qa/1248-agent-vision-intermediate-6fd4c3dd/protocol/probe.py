"""Inspect only two SHA-pinned, publicly downloadable QA crop derivatives."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shlex
import ssl
import sys
from urllib import error, request

from PIL import Image

HERE = Path(__file__).resolve().parent
URL = "https://llm.wavespeed.ai/v1/chat/completions"
MODEL = "openai/gpt-4.1-mini"
PUBLIC = "https://raw.githubusercontent.com/ganjmeng/ComfyArt/d799fff1211f0e68d15fa0e742a199b5491d2a77/qa/1226-view-canvas-real-loomi-crop-50868d32/"
PINS = {
    320: (88, "b3bedb26b551d7389bcae2a519cf711bdbacbe8bc093841853051e0bfa9c16e4",
          "4d2bea6734d8ecb0129cc64c911522152b3ba2b2ef9093f66548b04d5b81a8db"),
    390: (107, "5ceecf9c0f94571d151d9109182e1d7a27a735006572ef8e3ed3a9706f15ee5e",
          "55270bcb81cb217ba421e7808c6a65f15531d5d3f6d421d85c4fdf226f84441b"),
}
PROMPT = ("Look at each attached crop. For each image, state which side the dominant painted stroke approaches "
          "the lettering from, its dominant color, and one warm accent color. Answer one short line per image.")
TOOL_SHA = "be9e87955d353094c8f0cc7750f91e68c6962c089e77cbb827ff2294b38d51ae"

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def jpeg(path, width):
    height, png_hash, jpeg_hash = PINS[width]
    name = f"mcp-crop-{width}.png"
    png = (path / name).read_bytes()
    assert sha256(png).hexdigest() == png_hash
    with Image.open(BytesIO(png)) as image:
        assert image.format == "PNG" and image.size == (width, height)
        rgb = image.convert("RGB")
        rgb.thumbnail((1568, 1568))
        buf = BytesIO()
        rgb.save(buf, "JPEG", quality=85)
        data = buf.getvalue()
    assert sha256(data).hexdigest() == jpeg_hash
    receipt = {"mime": "image/jpeg", "width": width, "height": height, "bytes": len(data),
               "public_png_url": PUBLIC + name, "public_png_sha256": png_hash, "jpeg_sha256": jpeg_hash}
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64encode(data).decode()}"}}, receipt

def media_history(parts, sizes, stage):
    schema = (HERE.parent / "tool-schemas-940e.json").read_bytes()
    assert sha256(schema).hexdigest() == TOOL_SHA
    view_tool, = [tool for tool in json.loads(schema) if tool["function"]["name"] == "view_canvas"]
    crop = {"x": 507, "y": 508, "width": 1546, "height": 423}
    called = [{"id": f"call_view_{width}", "type": "function", "function": {"name": "view_canvas",
               "arguments": json.dumps({"ids": ["shape:test"], "crop": crop, "max_px": width})}} for width in sizes]
    results = [{"role": "tool", "tool_call_id": f"call_view_{width}",
                "content": json.dumps({"crop": crop, "width": width, "height": PINS[width][0]})} for width in sizes]
    visual = [{"role": "user", "content": [{"type": "text", "text": f"Canvas crop at {width}px"}, part]}
              for width, part in zip(sizes, parts[1:], strict=True)]
    initial = [{"role": "user", "content": PROMPT}, {"role": "assistant", "content": None, "tool_calls": called}]
    grouped = initial + results + visual
    interleaved = initial + [item for pair in zip(results, visual, strict=True) for item in pair]
    assert grouped[:3] == interleaved[:3] and grouped[-1] == interleaved[-1]
    assert grouped[3:5] == interleaved[3:5][::-1]
    return (grouped if stage == "grouped" else interleaved), [view_tool]

def run(stage, original, bindings):
    output = HERE/f"{stage}.json"
    if output.exists():
        raise SystemExit("Existing stage receipt. No repeat request.")
    sizes = {"one": (320,), "two": (320,390), "grouped": (320,390), "interleaved": (320,390)}[stage]
    parts = [{"type": "text", "text": PROMPT}]
    images = []
    for width in sizes:
        part, receipt = jpeg(original, width)
        parts.append(part)
        images.append(receipt)
    if stage in {"grouped", "interleaved"}:
        messages, tools = media_history(parts, sizes, stage)
        body = {"model": MODEL, "messages": messages, "max_tokens": 128, "tools": tools, "tool_choice": "auto"}
    else:
        messages = [{"role": "user", "content": parts}]
        tools = []
        body = {"model": MODEL, "messages": messages, "max_tokens": 128}
    wire = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert wire.count(b"data:image/jpeg;base64,") == len(sizes)
    assert len(wire) < 31_000
    auth = next(shlex.split(row.partition("=")[2])[0] for row in bindings.read_text().splitlines()
                if row.removeprefix("export ").startswith("WAVESPEED_API_KEY="))
    req = request.Request(URL, data=wire, headers={"Authorization": f"Bearer {auth}",
                                                  "Content-Type": "application/json",
                                                  "User-Agent": "ComfyArt-vision-compatibility/1"})
    tls = ssl.create_default_context(cafile=os.getenv("SSL_CERT_FILE") or os.getenv("CODEX_PROXY_CERT"))
    opener = request.build_opener(NoRedirect(), request.HTTPSHandler(context=tls))
    event = {"stage": stage, "model": MODEL, "endpoint": "/v1/chat/completions", "max_tokens": 128,
             "request_sha256": sha256(wire).hexdigest(), "request_bytes": len(wire),
             "message_roles": [message["role"] for message in messages], "tool_count": len(tools), "images": images}
    try:
        with opener.open(req, timeout=40) as response:
            raw = response.read(500_000)
            event["http"] = response.status
    except error.HTTPError as exc:
        raw = exc.read(250_000)
        event["http"] = exc.code
    except (error.URLError, TimeoutError, OSError) as exc:
        raw = b""
        event["network_error"] = type(exc).__name__
    try:
        reply = json.loads(raw)
    except (ValueError, UnicodeError):
        reply = {}
    event["usage"] = reply.get("usage")
    event["cost_usd"] = (reply.get("usage") or {}).get("cost", reply.get("cost"))
    err = reply.get("error") or {}
    if isinstance(err, dict) and err:
        event["error"] = {f: str(err[f]).replace(auth, "[redacted]")[:450]
                          for f in ("code", "type", "param", "message") if f in err}
    choices = reply.get("choices") or []
    if choices:
        choice = choices[0]
        answer = str((choice.get("message") or {}).get("content") or "").replace(auth, "[redacted]")
        event["answer"] = answer[:1050]
        event["finish_reason"] = choice.get("finish_reason")
        event["reported_model"] = reply.get("model")
    ref = reply.get("id") or reply.get("requestId")
    if ref:
        event["provider_request_sha256"] = sha256(str(ref).encode()).hexdigest()
    with output.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(event, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(event, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    lane, archive, private_binding = sys.argv[1:]
    run(lane, Path(archive), Path(private_binding))
