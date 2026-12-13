from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
target = ROOT / "dihua-editorial.zip"
with ZipFile(target, "w") as bundle:
    for name in ("SKILL.md", "layout.json"):
        item = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
        item.external_attr = 0o644 << 16
        item.compress_type = ZIP_DEFLATED
        bundle.writestr(item, (ROOT / name).read_bytes())
print(sha256(target.read_bytes()).hexdigest())
