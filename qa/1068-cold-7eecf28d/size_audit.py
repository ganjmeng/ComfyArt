"""Read archived files through the shared size policy, without generating or resizing."""
import json
import sys
from hashlib import sha256
from pathlib import Path

# Install the repository test host before importing the application.
import conftest  # noqa: F401
from ComfyArt.api.skill_size import file_pixels, ratio_error, ratio_ok, reconcile, size_notice


def audit(root, spec, target):
    data = (root / spec["path"]).read_bytes()
    if sha256(data).hexdigest() != spec["sha256"]:
        raise ValueError(spec["path"])
    actual = file_pixels(data)
    if not actual or list(actual) != spec["pixels"]:
        raise ValueError("Source dimensions differ from the receipt")
    return {
        **reconcile(target, actual),
        "relative_ratio_error": str(ratio_error(target, actual)),
        "ratio_ok": ratio_ok(target, actual),
        "notice": size_notice(target, actual),
    }


if __name__ == "__main__":
    assets, manifest, width, height = sys.argv[1:]
    specs = json.loads(Path(manifest).read_text())
    result = {key: audit(Path(assets), spec, (int(width), int(height))) for key, spec in specs.items()}
    print(json.dumps(result, ensure_ascii=False, indent=2))
