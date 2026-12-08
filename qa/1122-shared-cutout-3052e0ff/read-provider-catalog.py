"""Read two official model schemas via a single GET. Do not store account credentials or full catalog."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import sys
from urllib.request import HTTPRedirectHandler, Request, build_opener

URL = "https://api.wavespeed.ai/api/v3/models"
IDS = {"wavespeed-ai/qwen-image-2.0/text-to-image", "wavespeed-ai/image-background-remover"}
SAFE_FIELDS = {"type", "minLength", "maxLength", "maximum", "minimum", "description", "default", "enum", "x-hidden"}

class DenyRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def key_from(path):
    stat = path.stat()
    assert stat.st_uid == os.getuid() and stat.st_mode & 0o077 == 0
    for line in path.read_text().splitlines():
        name, equals, value = line.strip().removeprefix("export ").partition("=")
        if equals and name.strip() == "WAVESPEED_API_KEY":
            [key] = shlex.split(value, comments=True)
            assert key
            return key
    raise ValueError("WaveSpeed credential is missing from the protected provider configuration")

def main():
    opener = build_opener(DenyRedirect())
    request = Request(URL, method="GET", headers={"Authorization": "Bearer " + key_from(Path(sys.argv[1])),
                                                  "Accept": "application/json", "Accept-Encoding": "identity"})
    with opener.open(request, timeout=25) as response:
        assert response.status == 200 and response.geturl() == URL
        raw = response.read(64 * 2**20 + 1)
    assert len(raw) < 64 * 2**20
    models = json.loads(raw)["data"]
    found = []
    for model in models:
        if model.get("model_id") not in IDS:
            continue
        specs = model.get("api_schema", {}).get("api_schemas", [])
        request_fields = []
        responses = []
        for spec in specs:
            schema = spec.get("request_schema") or {}
            request_fields.append({
                name: {k: v for k, v in field.items() if k in SAFE_FIELDS}
                for name, field in schema.get("properties", {}).items() if isinstance(field, dict)
            })
            responses.append(sorted((spec.get("response_schema") or {}).get("properties", {})))
        found.append({"id": model["model_id"], "base_price_usd": model.get("base_price"),
                      "request_fields": request_fields, "response_fields": responses,
                      "description": model.get("description", "")})
    assert {model["id"] for model in found} == IDS
    print(json.dumps({"method": "GET", "url": URL, "http": 200,
                      "time_utc": datetime.now(timezone.utc).isoformat(),
                      "catalog_response_sha256": sha256(raw).hexdigest(), "models": found},
                     ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
