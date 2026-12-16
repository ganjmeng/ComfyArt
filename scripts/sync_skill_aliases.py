"""Refresh the browser's reserved names without booting ComfyUI."""
import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    # Keep raw lookup keys. Slugifying "Banner Design" would reserve an
    # unrelated personal ID ("banner-design") that the backend never resolves.
    names = runpy.run_path(str(ROOT / "bot/skill_output.py"))["_BY_NAME"]
    aliases = {name for name, sid in names.items() if name != sid}
    # Legacy chat labels also accepted by api.skill_param_guard._aliases.
    for lang in ("en", "zh"):
        labels = json.loads((ROOT / f"src/locales/{lang}.json").read_text(encoding="utf-8"))
        aliases.update(labels[key].casefold() for key in ("skills.portraitStudio", "skills.productToPackaging"))
    data = json.dumps(sorted(aliases), ensure_ascii=False, indent=2)
    (ROOT / "src/skillOutputAliases.json").write_text(data + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
