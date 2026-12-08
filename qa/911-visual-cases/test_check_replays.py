import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CHECKER = Path(__file__).with_name("check_replays.py")


class EvidenceCoverageTests(unittest.TestCase):
    def run_checker(self, case, *arguments, expected_count=2):
        with tempfile.TemporaryDirectory() as temporary:
            qa = Path(temporary) / "qa"
            suite = qa / "visual-cases"
            suite.mkdir(parents=True)
            checker = suite / CHECKER.name
            shutil.copyfile(CHECKER, checker)
            receipt = {"task": "known-original"}
            (qa / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
            valid_case = {
                "skill": "first",
                "evidence": {
                    "receipts": [{"path": "../receipt.json", "checks": receipt}],
                    "files": [],
                },
            }
            cases = [valid_case] if case is None else [valid_case, case]
            manifest = {"expectedCaseCount": expected_count, "cases": cases}
            (suite / "CASES.json").write_text(json.dumps(manifest), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(checker), *arguments],
                check=False,
                capture_output=True,
                text=True,
            )

    def test_default_run_fails_when_any_case_lacks_evidence(self):
        completed = self.run_checker({"skill": "unarchived"})
        self.assertEqual(completed.returncode, 2)
        self.assertIn("no verifiable evidence for unarchived", completed.stderr)

    def test_default_run_fails_when_an_evidence_record_is_empty(self):
        completed = self.run_checker({
            "skill": "empty",
            "evidence": {"receipts": [], "files": []},
        })
        self.assertEqual(completed.returncode, 1)
        self.assertIn("PASS first:", completed.stdout)
        self.assertIn("FAIL empty: no receipt or media entries", completed.stdout)

    def test_default_run_fails_when_a_frozen_case_is_removed(self):
        completed = self.run_checker(None)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("expected 2 frozen cases, found 1", completed.stderr)

    def test_default_run_fails_when_a_receipt_verifies_no_fields(self):
        completed = self.run_checker({
            "skill": "unchecked",
            "evidence": {
                "receipts": [{"path": "../receipt.json", "checks": {}}],
                "files": [],
            },
        })
        self.assertEqual(completed.returncode, 1)
        self.assertIn("no receipt fields to verify", completed.stdout)

    def test_explicit_subset_can_still_be_run(self):
        completed = self.run_checker({"skill": "unarchived"}, "first")
        self.assertEqual(completed.returncode, 0)
        self.assertIn("PASS first:", completed.stdout)


if __name__ == "__main__":
    unittest.main()
