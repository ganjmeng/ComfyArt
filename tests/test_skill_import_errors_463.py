"""#463 v2 — ZIP/folder import errors, atomic no-write, no silent overwrite (real src/skills.ts + fflate, in-memory store)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "node_modules/.bin/rolldown").exists() or not shutil.which("node"), reason="needs node + npm install")
DIALOG = (ROOT / "src/ui/SkillImportDialog.tsx").read_text()
CSS = (ROOT / "src/styles/overlays.css").read_text()
EN = json.loads((ROOT / "src/locales/en.json").read_text())
ZH = json.loads((ROOT / "src/locales/zh.json").read_text())

ERR = {
    "zh": {"noSkillMd": "未找到 SKILL.md", "unreadable": "无法读取这个文件", "tooLarge": "文件超过 20MB"},
    "en": {"noSkillMd": "No SKILL.md found", "unreadable": "Couldn't read this file", "tooLarge": "File is larger than 20 MB"},
}


@lru_cache(maxsize=1)
def report() -> dict:
    out = Path(os.environ.get("TMPDIR", "/tmp")) / f"import463-{os.getpid()}.mjs"
    subprocess.run([str(ROOT / "node_modules/.bin/rolldown"), "-c", "tests/js/import463/rolldown.config.mjs"], cwd=ROOT, check=True,
                   capture_output=True, env={**os.environ, "OUT": str(out)})
    return json.loads(subprocess.run(["node", str(out)], check=True, capture_output=True, text=True, timeout=60).stdout)


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("case,code", [
    ("noSkillMd", "noSkillMd"),
    ("notes", "noSkillMd"),
    ("corrupt", "unreadable"),
    ("notZip", "unreadable"),
    ("slipDots", "unreadable"),
    ("slipAbs", "unreadable"),
    ("tooLarge", "tooLarge"),
    ("tooLargeUnzipped", "tooLarge"),
])
def test_each_error_message_and_writes_nothing(lang: str, case: str, code: str) -> None:
    r = report()[lang][case]
    assert r["ok"] is False
    assert r["message"] == ERR[lang][code]
    assert r["writes"] == 0  # atomic: no file, no upload


def test_limit_is_20mb() -> None:
    assert report()["maxBytes"] == 20 * 1024 * 1024


def test_import_publishes_only_after_resources_are_ready() -> None:
    assert report()["publication"] == {
        "shownWhilePending": False, "attachment": "hi", "imageCount": 1,
    }


def test_failed_import_cleans_up_and_retry_can_reuse_the_id() -> None:
    assert report()["failedWrite"] == {
        "rejected": True, "visibleAfterFailure": False, "remainingAfterFailure": [], "retryId": "poster",
    }


def test_already_committed_import_recovers_from_lost_response() -> None:
    assert report()["lostAcknowledgment"] == {"id": "poster", "attachment": "hi"}


def test_concurrent_imports_keep_both_attachment_sets() -> None:
    assert report()["concurrentImports"] == {
        "ids": ["poster", "poster-2"], "contents": ["hi", "Different bytes"],
    }


def test_concurrent_markdown_and_zip_keep_separate_ids() -> None:
    assert report()["concurrentMarkdownAndZip"] == {
        "visibleWhilePending": ["poster"],
        "ids": ["poster-2", "poster-3"],
        "instructions": ["Use the mobile crop.", "Use the editorial crop."],
        "plainFiles": [],
        "zipAttachment": "Editorial attachment",
        "originalUnchanged": True,
    }


def test_zip_reports_expanded_size_limit_before_materializing_entries() -> None:
    result = report()["zipPreflight"]
    assert result["compressedBelowCap"]
    assert result["rejected"] == {"ok": False, "message": ERR["en"]["tooLarge"], "writes": 0}
    assert result["extractedEntries"] == 0


def test_zip_can_import_with_exactly_twenty_mebibytes_of_members() -> None:
    result = report()["zipAtLimit"]
    assert result == {"id": "poster", "skipped": ["first.bin", "second.bin"]}


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_valid_zip_imports(lang: str) -> None:
    r = report()[lang]
    assert r["ok"]["ok"] is True
    assert "comfyart/skills/poster/SKILL.md" in r["okFiles"]


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_duplicate_name_saves_new_skill_and_keeps_original(lang: str) -> None:
    # Mutation m1 (freeSkillId dropped -> overwrite) trips the ids / origSame asserts here.
    r = report()[lang]["dup"]
    assert "error" not in r, r
    assert r["ids"] == ["poster-2", "poster-3"]  # 2nd import -> -2, 3rd -> -3
    assert r["names"] == ["Poster", "Poster"]  # display name unchanged
    assert r["skillMds"] == ["comfyart/skills/poster-2/SKILL.md", "comfyart/skills/poster-3/SKILL.md", "comfyart/skills/poster/SKILL.md"]
    assert "NEW" in r["secondMd"]
    assert r["origSame"] is True  # original skill files byte-for-byte unchanged


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_same_zip_three_times_and_old_sha256_unchanged(lang: str) -> None:
    r = report()[lang]["same3"]
    assert "error" not in r, r
    assert r["ids"] == ["poster", "poster-2", "poster-3"]
    assert r["names"] == ["Poster", "Poster", "Poster"]
    assert r["dirs"] == ["poster", "poster-2", "poster-3"]
    assert r["shaBefore"] and r["shaAfter"] == r["shaBefore"]


def test_external_packages_cannot_take_a_builtin_skill_id() -> None:
    result = report()["builtinImports"]
    assert result["ids"] == ["banner-design-director-2", "banner-design-director-3", "banner-design-director-4"]
    assert result["builtInEntries"] == [True] and result["builtinUnchanged"] is True
    assert result["importedInstructions"] == "External workflow"
    assert result["guide"] == "Keep one type family."
    assert result["externalHasOutputLock"] is False
    assert "comfyart/skills/banner-design-director/SKILL.md" not in result["files"]


def test_colliding_folder_import_preserves_legacy_personal_data() -> None:
    assert report()["builtinLegacyFolder"] == {"id": "banner-design-director-2", "legacyUnchanged": True}


def test_new_agent_skill_reserves_builtin_ids() -> None:
    assert report()["builtinAgentCreation"] == {"id": "banner-design-director-2", "builtinFileExists": False}


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_standalone_skill_read_and_identity(lang: str) -> None:
    result = report()[lang]["standalone"]
    assert result["ids"] == ["banner-design-director-2", "banner-design-director-3", "banner-design-director-4"]
    assert result["instructions"] == ["Plan one premium hero.", "Plan the mobile hero."]
    assert result["names"] == ["Banner Design Director"] * 3
    assert result["originalUnchanged"] and not result["builtinFileExists"]
    assert result["zipManifest"] == "responsive"
    assert result["phases"] == ["extract"]
    assert result["unnamed"]["id"] and result["unnamed"]["id"] == result["unnamed"]["name"]
    assert report()[lang]["oversizeMarkdown"] == {"ok": False, "message": ERR[lang]["tooLarge"], "writes": 0}


def test_new_form_skill_reserves_builtin_ids() -> None:
    assert report()["builtinFormCreation"] == {
        "id": "banner-design-director-2", "instructions": "Created manually", "builtinFileExists": False,
    }


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_skill_tool_edits_by_id_and_never_overwrites_ambiguous_name(lang: str) -> None:
    r = report()[lang]["tool"]
    assert r.get("list") == ["poster", "poster-2"], r  # list returns ids
    assert r["byId"] == {"saved": "Poster", "id": "poster-2", "description": ""} and r["editedInstr"] == "EDITED"
    assert r["otherSame"] is True  # the other same-name skill is byte-identical
    assert r["byName"] == {"saved": "Poster", "id": "poster-3", "description": ""}  # two match -> new skill
    assert r["bothSame"] is True


SKIPPED = {"zh": "不支持的文件已跳过：tool.exe", "en": "Unsupported files were skipped: tool.exe"}


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_import_lands_on_new_skill_detail(lang: str) -> None:
    r = report()[lang]["landing"]
    assert "error" not in r, r
    # Mutation m8 (land on the old id) trips this ids assertion.
    assert r["ids"] == ["poster", "poster-2", "poster-3"]  # duplicate lands on the new -2/-3 id, never the old one
    assert r["origSame"] is True  # original byte-identical after the duplicate imports
    assert r["skipped"] == ["tool.exe"] and r["skipId"] == "poster-4"
    assert set(r) >= {"ids", "skipToast"} and "guides" not in r and "skipGuide" not in r  # #487 ruling: no guide field
    assert r["skipToast"] == SKIPPED[lang]  # second half of main's skillsDialog.importedSkipped, shown once via main's toast
    assert r["noSkipToasts"] == ["", "", ""]  # nothing skipped -> no toast


def test_import_navigation_wiring_and_old_notice_removed() -> None:
    page = (ROOT / "src/home/Skills.tsx").read_text()
    dlg = (ROOT / "src/ui/SkillsDialog.tsx").read_text()
    assert "openSkillEditor(landing.id)" in page and "if (landing.skipped) showMemoryToast(landing.skipped, 'info')" in page
    assert "skillsImport.skipped" not in EN and "skillsImport.skipped" not in ZH
    assert "<SkillsDialog" not in page  # HomeApp already mounts the dialog
    assert "skills-import-note" not in page and "skillsImport.done" not in page
    assert "skillsImport.done" not in EN and "skillsImport.done" not in ZH
    assert "setView({ kind: 'edit', skill: s })" in dlg  # #484 skill page (Preview/Code)
    assert EN["skillsImport.release"] == "Release to import" and ZH["skillsImport.release"] == "松开以导入"  # drag-over copy unchanged


def test_progress_copy_upload_then_extract() -> None:
    assert "skillsImport.importing" not in EN and "skillsImport.importing" not in ZH
    assert ZH["skillsImport.uploading"] == "上传中...{0}%" and ZH["skillsImport.extracting"] == "解析中..."
    assert EN["skillsImport.uploading"] == "Uploading...{0}%" and EN["skillsImport.extracting"] == "Extracting..."
    assert "t('skillsImport.uploading', progress.pct)" in DIALOG and "t('skillsImport.extracting')" in DIALOG
    assert "importSkillFile(file, setProgress)" in DIALOG


def test_close_x_writes_nothing() -> None:
    # Only the top-right × closes; it just unmounts the dialog (no import, no write). Behavioural check is Playwright.
    page = (ROOT / "src/home/Skills.tsx").read_text()
    assert "onClose={() => setImporting(false)}" in page
    assert "onClose={onClose}" in DIALOG and "common.cancel" not in DIALOG
    run = DIALOG[DIALOG.index("const run ="):DIALOG.index("const takeFile")]
    assert "onClose" not in run  # closing never goes through the import path


def test_skill_tool_wired_with_id() -> None:
    bl = (ROOT / "src/botLayout.ts").read_text()
    assert "skill: async (_editor, args) => skillTool(args)" in bl and "s.name === args.name" not in bl
    canvas = (ROOT / "api/mcp_tools/canvas.py").read_text()
    seg = canvas[canvas.index('"skill": _tool('):canvas.index('"custom_workflow"')]
    assert '"id": {"type": "string"}' in seg


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_folder_import_unchanged(lang: str) -> None:
    r = report()[lang]["folder"]
    assert r["id"] == "poster" and r["skillMds"] == ["comfyart/skills/poster/SKILL.md"]


def test_dialog_copy_and_error_in_drop_zone() -> None:
    assert ZH["skillsImport.title"] == "导入技能" and EN["skillsImport.title"] == "Import a skill"
    assert EN["skillsImport.drop"] == "Drop SKILL.md, a Skill folder, or a ZIP file here" and ZH["skillsImport.drop"] == "将 SKILL.md、技能文件夹或 ZIP 文件拖到此处"
    assert ZH["skillsImport.note.formats"] == "支持 Claude Code、Codex 及其他标准技能格式"
    assert EN["skillsImport.note.formats"] == "Supports Claude Code, Codex, and other standard skill formats"
    assert ZH["skillsImport.note.skillMd"] == "文件夹和 ZIP 文件必须包含 SKILL.md"
    assert EN["skillsImport.note.skillMd"] == "Folders and ZIP files must include SKILL.md"
    for lang, d in (("zh", ZH), ("en", EN)):
        for code, text in ERR[lang].items():
            assert d[f"skillsImport.error.{code}"] == text
        assert not any("点击" in v or "click to" in v.lower() for k, v in d.items() if k.startswith("skillsImport."))
    drop = DIALOG[DIALOG.index('className="ca-skimport__drop"'):DIALOG.index("</button>", DIALOG.index('data-testid="skill-import-drop"'))]
    assert 'data-testid="skill-import-error"' in drop  # error rendered inside the drop zone
    assert "data-error=" in drop and "fileInput.current?.click()" in drop
    assert ".ca-skimport__drop[data-error]" in CSS and "#e74c3c" in CSS
    assert "common.cancel" not in DIALOG and "ca-panel__foot" not in DIALOG  # only the top-right ×
    assert "Icons.uploadArrow" in DIALOG
    assert "skillsImport.note.formats" in DIALOG and "skillsImport.note.skillMd" in DIALOG
    # no conflict dialog / prompt: duplicates import silently as a new skill
    assert "onConflict" not in DIALOG and "skill-import-conflict" not in DIALOG and "keepBoth" not in DIALOG
    assert not any(k.startswith("skillsImport.conflict") for d in (ZH, EN) for k in d)
    assert ZH["skillsImport.menu"] == "导入技能" and EN["skillsImport.menu"] == "Import a Skill"
    assert ZH["skillsImport.drop"].endswith("拖到此处") and "拖到这里" not in ZH["skillsImport.drop"]


def test_no_guide_coachmark_487() -> None:
    """#487 product ruling: the import guide bubble moved to #464; none of it stays here."""
    dlg = (ROOT / "src/ui/SkillsDialog.tsx").read_text()
    css = (ROOT / "src/styles/overlays.css").read_text()
    lib = (ROOT / "src/skills.ts").read_text()
    for gone in ("skill-import-guide", "ca-coach", "skillImportGuideAtom", "openImportedSkill", "onCoachDone"):
        assert gone not in dlg, gone
    assert "ca-coach" not in css and "guide:" not in lib
    for k in ("skillsImport.created", "skillsImport.skip", "skillsImport.next"):
        assert k not in EN and k not in ZH, k
    assert all(v.strip() for d in (ZH, EN) for k, v in d.items() if k.startswith("skillsImport."))  # no empty keys


def test_progress_real_bytes_monotonic_to_100() -> None:
    # Mutation m9 (hardcoded N) trips this.
    r = report()["progress"]
    p = r.get("pcts")
    assert p and len(p) >= 3, r  # read in several chunks
    assert all(a <= b for a, b in zip(p, p[1:])), p
    assert p[-1] == 100 and len(set(p)) >= 3, p
    assert r["phases"][-1] == "extract" and "extract" not in r["phases"][:-1]


def test_folder_drop_shows_only_extracting() -> None:
    # No real byte progress for a dropped folder: phase goes straight to extract, so only 解析中.../Extracting... shows.
    walk = DIALOG[DIALOG.index("run(async () => { setProgress({ phase: 'extract' })"):]
    assert walk.index("setProgress({ phase: 'extract' })") < walk.index("await walk(entry, out)")
    assert "importEntries(out, entry.name" in walk and "setProgress" not in walk[walk.index("await walk"):walk.index("importEntries(out")]
    assert "progress.phase === 'upload' ? t('skillsImport.uploading', progress.pct) : t('skillsImport.extracting')" in DIALOG


def test_listed_attachment_204_cannot_publish_an_empty_revision() -> None:
    assert report()["listedResource"] == {
        "readBlocked": True, "snapshotBlocked": True, "staleBlocked": True,
        "intact": True, "writes": 0, "empty": "",
    }


def test_concurrent_edits_keep_agent_updates_and_reject_conflicts_before_writing() -> None:
    assert report()["concurrent"] == {
        "name": "Cover", "instructions": "New guide", "images": {},
        "files": {"files/ref.md": "", "more.md": "extra"}, "versions": 3,
        "conflict": True, "overlap": True, "noWrites": True, "deleted": True, "resurrected": False,
    }


def test_folder_replacement_and_history_keep_the_right_skill_source() -> None:
    assert report()["skillSource"] == {
        "edited": ["Sample"], "imported": None, "guide": "Guide", "back": ["Sample"], "forward": None,
    }


def test_failed_folder_revision_keeps_the_previous_brief_and_references() -> None:
    assert report()["failedUpdate"] == {"failed": True, "unchanged": True}


def test_package_selection_precedes_writes_and_isolates_nested_guides() -> None:
    assert report()["collection"] == {
        "pending": 0, "roots": ["kit/", "kit/design-templates/print/"], "isolated": True,
        "files": {"references/SKILL.md": "Example document", "references/guide.md": "Root guide"},
        "guide": "Print guide", "uploads": ["upload:skill-print-proof.png", "upload:skill-print-2-proof.png"],
    }


def test_open_design_catalog_preserves_only_the_selected_visual_references() -> None:
    assert report()["openDesign"] == {
        "standalone": {"DESIGN.md": "Reference only"}, "bad": [False, 0], "pending": 0,
        "roots": ["design-systems/chalk/", "design-systems/indigo/"], "id": "design-indigo",
        "isolated": True, "files": ["DESIGN.md", "USAGE.md", "manifest.json", "tokens.css"],
        "design": "Spacing: indigo", "revision": True,
        "tokens": ":root { --gap: 9px; }", "usage": "Leave room for the title",
    }


def test_wrapped_design_catalog_keeps_member_boundaries() -> None:
    assert report()["wrappedDesign"] == {
        "blocked": True, "native": "kit", "sameName": "design-design-systems", "single": "design-paper",
        "roots": ["kit/design-systems/ink/", "kit/design-systems/paper/"],
        "pending": 0, "rejected": True, "before": 0, "chosen": "design-ink",
        "files": ["DESIGN.md", "USAGE.md", "manifest.json", "tokens.css"], "text": "Spacing: ink",
    }
