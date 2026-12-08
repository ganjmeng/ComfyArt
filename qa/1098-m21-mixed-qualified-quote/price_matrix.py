"""Read authenticated price estimates and reconcile balance without any supplier upload or job."""
from argparse import ArgumentParser
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ORIGIN = "https://api.wavespeed.ai"
BALANCE = "/api/v3/balance"
PRICE = "/api/v3/model/price"
MODEL = "alibaba/wan-3.0/reference-to-video"
PUBLIC_ROOT = "https://raw.githubusercontent.com/ganjmeng/ComfyArt"
VIDEO = {
    "url": f"{PUBLIC_ROOT}/2b1bb4f87936cbb2668492bdd020043cc9467909/qa/97-real-skills/M21.mp4",
    "sha256": "cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb",
    "size": 2868607,
}
IMAGE_SPECS = (
    ("primary-control.png", "becd22c736207c9b4e05812204d8bea7f1a4f947fd0669d2c0cb875f222795cd", 2005),
    ("corroborating-control.png", "eee8e4685d55bec8b53d8f064a5b8d12c49066d8f43d5f36b1114d6315f24c38", 1010),
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_pins(opener, items):
    for item in items:
        with opener.open(Request(item["url"], method="GET"), timeout=40) as response:
            content = response.read(item["size"] + 1)
        assert len(content) == item["size"]
        assert sha256(content).hexdigest() == item["sha256"]


def key_from(path):
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key == "WAVESPEED_API_KEY":
            value = value.strip().strip("\"'")
            if value:
                return value
    raise RuntimeError("WaveSpeed key missing from the supplied env file")


def provider(opener, endpoint, key, parameters=None):
    assert (endpoint, parameters is None) in ((BALANCE, True), (PRICE, False))
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    request = Request(
        ORIGIN + endpoint, headers=headers,
        method="GET" if parameters is None else "POST",
        data=None if parameters is None else json.dumps(parameters).encode(),
    )
    try:
        response = opener.open(request, timeout=50)
    except HTTPError as error:
        response = error
    with response:
        payload = response.read(65536)
        status = response.status
    try:
        decoded = json.loads(payload, parse_float=Decimal)
    except (ValueError, UnicodeDecodeError):
        decoded = {}
    return status, decoded, sha256(payload).hexdigest()


def balance(opener, key):
    status, decoded, digest = provider(opener, BALANCE, key)
    value = (decoded.get("data") or {}).get("balance")
    assert status == 200 and decoded.get("code") == 200 and isinstance(value, (int, Decimal)), (
        status, decoded.get("code"),
    )
    return Decimal(value), digest


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive_sha")
    parser.add_argument("--credentials-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert len(args.archive_sha) == 40 and all(c in "0123456789abcdef" for c in args.archive_sha)
    controls_url = f"{PUBLIC_ROOT}/{args.archive_sha}/qa/1098-m21-mixed-qualified-quote/controls"
    images = [{"url": f"{controls_url}/{name}", "sha256": digest, "size": size}
              for name, digest, size in IMAGE_SPECS]
    opener = build_opener(NoRedirect())
    read_pins(opener, [VIDEO, *images])
    key = key_from(args.credentials_file)
    before, hash_before = balance(opener, key)
    scope = {"resolution": "720p", "aspect_ratio": "1:1", "duration": 5, "generate_audio": False,
             "reference_videos": [VIDEO["url"]]}
    outputs = []
    # The journal is created before any estimate. It lets a retry inspect completed reads.
    with args.output.with_suffix(".attempt.json").open("x") as journal:
        json.dump({"provider": ORIGIN, "price_path": PRICE, "max_price_reads": 3, "upload_or_generation": 0}, journal)
    for count in range(3):
        model_input = dict(scope)
        model_input["prompt"] = "Turn Video 1 into a flat cel-shaded illustration in motion."
        if count:
            model_input["reference_images"] = [image["url"] for image in images[:count]]
            model_input["prompt"] += " Use Image 1 as the primary color and line reference."
        if count == 2:
            model_input["prompt"] += " Use Image 2 as the supporting shape reference."
        parameters = {"model_id": MODEL, "input": model_input}
        status, body, digest = provider(opener, PRICE, key, parameters)
        price_data = body.get("data") if status == 200 and body.get("code") == 200 else None
        amount = price_data.get("discounted_price") if isinstance(price_data, dict) else None
        list_price = price_data.get("price") if isinstance(price_data, dict) else None
        currency = price_data.get("currency") if isinstance(price_data, dict) else None
        outputs.append({
            "image_count": count, "http": status, "code": body.get("code"),
            "currency": currency if currency == "USD" else None,
            "discounted_usd": str(amount) if isinstance(amount, (int, Decimal)) else None,
            "list_usd": str(list_price) if isinstance(list_price, (int, Decimal)) else None,
            "response_sha256": digest, "parameters": parameters,
        })
    after, hash_after = balance(opener, key)
    record = {
        "scope": "official price read for public checksum-verified references; no generation",
        "source": VIDEO,
        "image_controls_ordered": images,
        "quotes": outputs,
        "balance_difference_usd": str(after - before),
        "balance_response_sha256": [hash_before, hash_after],
        "supplier_uploads": 0,
        "supplier_task_submits": 0,
    }
    with args.output.open("x") as result:
        json.dump(record, result, indent=2)
        result.write("\n")
    print([(row["image_count"], row["http"], row["code"], row["discounted_usd"]) for row in outputs])
    print("Wallet difference USD", after - before)


if __name__ == "__main__":
    main()
