"""Exercise the assertions locally with independently varied evidence records."""

import unittest
from copy import deepcopy
from hashlib import sha256

from replay_assertions import FROZEN, assert_avatar, assert_frozen_stop


class ReplayAssertionsTest(unittest.TestCase):
    def setUp(self):
        self.boards = {}
        for letter in FROZEN["boards"]:
            payload = f"synthetic board {letter}".encode()
            self.boards[letter] = {"shape": f"shape:{letter}", "url": f"/asset/{letter}",
                                   "pixels": FROZEN["board_pixels"], "sha256": sha256(payload).hexdigest(),
                                   "bytes": len(payload)}
        self.wire = [{"event": "submit", "body": {"aspect_ratio": "16:9"}} for _ in self.boards]
        self.direction = {"min_selections": 1, "max_selections": 1, "preselect": False, "options": [
            {"id": letter, "image_url": board["url"]} for letter, board in self.boards.items()
        ]}

    def frozen(self, **overrides):
        args = {"boards": self.boards, "wire": self.wire, "direction": self.direction,
                "checked": [], "approved_quotes": ["board-quote"], "final_shapes": []}
        assert_frozen_stop(**(args | overrides))

    def avatar(self, **overrides):
        uri = "/upload/selected"
        avatar = {"event": "submit", "body": {"aspect_ratio": "1:1", "images": [uri]}}
        args = {"selected": "B", "boards": self.boards, "approved_quotes": ["board-quote", "avatar-quote"],
                "generate_args": {"stage": 2, "count": 1, "ratio": "1:1", "refs": ["shape:B"], "ref_modes": ["content"]},
                "final": {"shape": "shape:avatar", "pixels": [2048, 2048]},
                "uploads": {uri: {key: self.boards["B"][key] for key in ("sha256", "bytes")}},
                "wire": [*self.wire, avatar], "wire_after_recovery": [*self.wire, avatar],
                "shapes_after_recovery": ["shape:A", "shape:B", "shape:C", "shape:avatar"]}
        assert_avatar(**(args | overrides))

    def test_accepts_frozen_and_explicit_avatar(self):
        self.frozen()
        self.avatar()

    def test_rejects_preselection_wrong_board_size_and_early_final(self):
        boards = deepcopy(self.boards)
        boards["B"]["pixels"] = [1920, 1080]
        for overrides in ({"checked": ["A"]}, {"boards": boards}, {"final_shapes": ["shape:avatar"]}):
            with self.subTest(overrides=overrides), self.assertRaises(AssertionError):
                self.frozen(**overrides)

    def test_rejects_wrong_original_upload_and_reused_quote(self):
        wrong = {key: self.boards["A"][key] for key in ("sha256", "bytes")}
        for overrides in ({"uploads": {"/upload/selected": wrong}}, {"approved_quotes": ["board-quote"] * 2}):
            with self.subTest(overrides=overrides), self.assertRaises(AssertionError):
                self.avatar(**overrides)

    def test_rejects_duplicate_submission_or_placement_after_recovery(self):
        avatar = {"event": "submit", "body": {"aspect_ratio": "1:1", "images": ["/upload/selected"]}}
        for overrides in ({"wire_after_recovery": [*self.wire, avatar, avatar]},
                          {"shapes_after_recovery": ["shape:A", "shape:B", "shape:C", "shape:avatar", "shape:avatar"]}):
            with self.subTest(overrides=overrides), self.assertRaises(AssertionError):
                self.avatar(**overrides)


if __name__ == "__main__":
    unittest.main()
