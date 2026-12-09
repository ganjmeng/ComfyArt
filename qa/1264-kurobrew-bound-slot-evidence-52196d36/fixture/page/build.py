"""Build one deterministic HTML document for local preview or shared place_html."""

import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
ASSETS = json.loads((ROOT / "assets.json").read_text(encoding="utf-8"))["assets"]
LAYOUT = json.loads((ROOT / "layout.json").read_text(encoding="utf-8"))
COPY = {line["key"]: line["text"] for line in LAYOUT["text"]}


def texts():
    result = {
        "brand": {"zh": COPY["brand"], "en": COPY["brand"]},
        "overview": {"zh": "概览", "en": "Overview"},
        "skip": {"zh": "跳到主要内容", "en": "Skip to main content"},
        "navigation": {"zh": "页内导航", "en": "Section navigation"},
        "language": {"zh": "语言", "en": "Language"},
        "kettle": {"zh": "温控壶", "en": "Kettle"},
    }
    for name in ("hero", "products", "pour", "grinder", "detail", "portrait"):
        result[name] = {lang: COPY[f"{name}_{lang}"] for lang in ("zh", "en")}
    zh, en = COPY["brandline"].split("/")
    result["brandline"] = {"zh": zh.strip(), "en": en.strip()}
    return result


def validated_routes(routes):
    assert set(routes) == set(ASSETS), "The route map needs exactly the four named media roles"
    for value in routes.values():
        url = urlsplit(value)
        if (not value or any(char.isspace() for char in value) or url.username or url.password
                or url.fragment or (url.scheme and url.scheme not in {"http", "https"})
                or value.startswith("//") or (url.scheme and not url.netloc)):
            raise ValueError(f"Invalid media route {value!r}")
    return routes


def default_routes(base):
    return validated_routes({key: f"{base.rstrip('/')}/{asset['file']}" for key, asset in ASSETS.items()})


def render(routes):
    route_map = validated_routes(routes)
    for image in LAYOUT["images"]:
        matches = [item for item in ASSETS.values() if item["file"] == image["file"]]
        item, = matches
        assert item["pixels"] == image["pixels"] and item["sha256"] == image["sha256"]
    translations = texts()
    values = {key: escape(translations[key]["zh"]) for key in translations}
    for key, item in ASSETS.items():
        safe = key.replace("-", "_")
        values[f"{safe}_src"] = escape(route_map[key], quote=True)
        values[f"{safe}_width"], values[f"{safe}_height"] = item["pixels"]
    values.update(LAYOUT["colors"])
    values["translations"] = json.dumps(translations, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    entry_path = ROOT / "index.template.html"
    return Template(entry_path.read_text(encoding="utf-8")).substitute(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    routes = parser.add_mutually_exclusive_group()
    routes.add_argument("--asset-base", default="/assets/")
    routes.add_argument("--routes", type=Path, help="JSON map of the four media IDs to final ComfyArt image URLs")
    args = parser.parse_args()
    selected = json.loads(args.routes.read_text(encoding="utf-8")) if args.routes else default_routes(args.asset_base)
    body = render(selected).encode()
    args.output.write_bytes(body)
    print(json.dumps({"bytes": len(body), "sha256": sha256(body).hexdigest(), "asset_routes": selected}, ensure_ascii=False))


if __name__ == "__main__":
    main()
