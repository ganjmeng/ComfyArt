"""Bounded diagnostics on public provider routes. Only synthetic text and tool metadata."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import ssl
import sys
from urllib import error, request

HOST = "https://llm.wavespeed.ai/v1"
MAIN_MODEL = "openai/gpt-4.1-mini"
ALTERNATIVE = "google/gemini-3.1-flash-lite"
FIXTURE = Path(__file__).resolve().parent
PROMPT = "Reply with exactly the word READY."
TOOL_PROMPT = ("Call the view_canvas function once using ids [\"shape:test\"], max_px=320, "
               "and crop x=507, y=508, width=1546, height=423. Do not answer in text.")
TOOLS_SHA = "be9e87955d353094c8f0cc7750f91e68c6962c089e77cbb827ff2294b38d51ae"

def key(path):
    return next(shlex.split(row.partition("=")[2])[0] for row in path.read_text().splitlines()
                if row.removeprefix("export ").startswith("WAVESPEED_API_KEY="))

def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

def hash_json(data):
    return sha256(encode(data)).hexdigest()

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def call(binding, model, stage, body=None):
    tls = ssl.create_default_context(cafile=os.getenv("SSL_CERT_FILE") or os.getenv("CODEX_PROXY_CERT"))
    opener = request.build_opener(NoRedirect(), request.HTTPSHandler(context=tls))
    path = "/models" if body is None else "/chat/completions"
    event = {"stage": stage, "method": "GET" if body is None else "POST", "path": f"/v1{path}", "model": model}
    if body is not None:
        assert set(body) <= {"model", "messages", "max_tokens", "temperature", "tools", "tool_choice"}
        assert body["model"] == model
        wire = encode(body)
        assert b"data:image" not in wire
        assert b"http://" not in wire and b"https://" not in wire
        assert b"/workspace/" not in wire
        assert len(wire) <= 200_000
        event.update({"request_sha256": hash_json(body), "request_bytes": len(wire),
                      "fields": sorted(body), "max_tokens": body["max_tokens"],
                      "tools": [row["function"]["name"] for row in body.get("tools", [])],
                      "tool_schema_sha256": hash_json(body["tools"]) if "tools" in body else None})
    else:
        wire = None
    req = request.Request(HOST + path, data=wire, headers={"Authorization": f"Bearer {binding}",
                            "Content-Type": "application/json", "User-Agent": "ComfyArt-vision-compatibility/1"})
    try:
        with opener.open(req, timeout=25) as response:
            returned = response.read(2_000_000)
            event["http"] = response.status
    except error.HTTPError as exc:
        returned = exc.read(250_000)
        event["http"] = exc.code
    except (error.URLError, TimeoutError, OSError) as exc:
        event["network_error"] = type(exc).__name__
        returned = b""
    try:
        result = json.loads(returned)
    except (ValueError, UnicodeError):
        result = {}
    if body is None:
        selected = next((entry for entry in result.get("data", []) if entry.get("id") == model), {})
        event["catalog"] = {field: selected[field] for field in (
            "id", "max_output_tokens", "max_input_tokens", "pricing", "supported_parameters"
        ) if field in selected}
    else:
        event["usage"] = result.get("usage")
        event["cost_usd"] = (result.get("usage") or {}).get("cost", result.get("cost"))
        err = result.get("error") or {}
        if isinstance(err, dict) and err:
            event["error"] = {field: str(err[field]).replace(binding, "[redacted]")[:350]
                              for field in ("code", "type", "param", "message") if field in err}
        choices = result.get("choices") or []
        if choices:
            choice = choices[0]
            msg = choice.get("message") or {}
            event["response"] = {"finish_reason": choice.get("finish_reason"), "reported_model": result.get("model"),
                                 "text": str(msg.get("content") or "").replace(binding, "[redacted]")[:350],
                                 "calls": [row.get("function") for row in msg.get("tool_calls") or []]}
        ref = result.get("id") or result.get("requestId")
        if ref:
            event["provider_request_sha256"] = sha256(str(ref).encode()).hexdigest()
    return event

def body(model, cap=64):
    return {"model": model, "messages": [{"role": "user", "content": PROMPT}], "max_tokens": cap}

def tool_body(stage):
    exact = (FIXTURE/"tool-schemas-940e.json").read_bytes()
    assert sha256(exact).hexdigest() == TOOLS_SHA
    tools = json.loads(exact)
    if stage == "tool-single-view":
        tools = [tool for tool in tools if tool["function"]["name"] == "view_canvas"]
    elif stage == "tool-single-ask":
        tools = [tool for tool in tools if tool["function"]["name"] == "ask_user"]
    elif stage in ("tool-all-minus-ask", "tool-high-cap-minus-ask"):
        tools = [tool for tool in tools if tool["function"]["name"] != "ask_user"]
    elif stage == "tool-full-ask-root-removed":
        ask = next(tool["function"]["parameters"] for tool in tools if tool["function"]["name"] == "ask_user")
        assert len(ask.pop("anyOf")) == 2
        assert len(ask["properties"]["questions"]["items"]["anyOf"]) == 2
    prompt = TOOL_PROMPT
    if stage == "tool-single-ask":
        prompt = "Call ask_user once with the prompt Ready? and two choices, Yes and No."
    cap = 32768 if stage in ("tool-high-cap", "tool-high-cap-minus-ask") else 64
    return {"model": MAIN_MODEL, "messages": [{"role": "user", "content": prompt}], "max_tokens": cap,
            "temperature": 0.2, "tool_choice": "auto", "tools": tools}

def save(stage, outcome):
    filename = FIXTURE / f"{stage}.json"
    with filename.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(outcome, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(outcome, ensure_ascii=False, indent=2))

def main():
    stage, binding_path = sys.argv[1:3]
    assert re.fullmatch(r"[a-z0-9-]+", stage)
    if (FIXTURE / f"{stage}.json").exists():
        raise SystemExit("This stage already has evidence; no repeat call.")
    bind = key(Path(binding_path))
    if stage == "catalog-main":
        saved = call(bind, MAIN_MODEL, stage)
    elif stage == "text-minimal":
        saved = call(bind, MAIN_MODEL, stage, body(MAIN_MODEL))
    elif stage in {"tool-single-view", "tool-full", "tool-single-ask", "tool-all-minus-ask", "tool-high-cap", "tool-high-cap-minus-ask", "tool-full-ask-root-removed"}:
        assert json.loads((FIXTURE/"text-minimal.json").read_text())["http"] == 200
        request_body = tool_body(stage)
        saved = call(bind, MAIN_MODEL, stage, request_body)
        if stage == "tool-full-ask-root-removed":
            original = tool_body("tool-full")
            actual = request_body["tools"]
            ask_index = next(i for i, item in enumerate(actual) if item["function"]["name"] == "ask_user")
            baseline_ask = original["tools"][ask_index]["function"]["parameters"]
            corrected_ask = actual[ask_index]["function"]["parameters"]
            removed = baseline_ask.pop("anyOf")
            assert original == request_body
            saved["schema_delta"] = {
                "changed_tool": "ask_user", "removed_key_path": "function.parameters.anyOf",
                "removed_root_branch_sha256": hash_json(removed),
                "nested_questions_branch_sha256": hash_json(corrected_ask["properties"]["questions"]["items"]["anyOf"]),
                "everything_else_identical": True,
            }
    elif stage == "catalog-alternative":
        saved = call(bind, ALTERNATIVE, stage)
    elif stage == "text-alternative":
        catalog = json.loads((FIXTURE/"catalog-alternative.json").read_text())["catalog"]
        assert catalog["id"] == ALTERNATIVE and {"tools", "tool_choice"} <= set(catalog["supported_parameters"])
        saved = call(bind, ALTERNATIVE, stage, body(ALTERNATIVE))
    else:
        raise SystemExit("Unknown stage")
    save(stage, saved)

if __name__ == "__main__":
    main()
