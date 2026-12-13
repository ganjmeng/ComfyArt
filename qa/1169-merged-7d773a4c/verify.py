from pathlib import Path
import json
from xml.etree import ElementTree

root = Path(__file__).resolve().parent
first = (root / "1154/pins.txt").read_text().splitlines()
combined = (root / "1169/pins.txt").read_text().splitlines()
final = (root / "1169/final-pins.txt").read_text().splitlines()
assert first[1:3] == ["a7c6ba5982c5d945db5530900244bac21465c76d","e2feae71c79a32bb6847c407eb1e697d21825c47"]
assert combined[1] == "ddb1613b0e48623080b55c6e815c5edb2669ea87"
assert final == ["f5096f21ae5232794e32792efdb21bef90e2f82c","be7d7f807442884be930f40e13b2b35448e7f14f","8fbc4c585bad8ade2bd2df9444e9cbf5e75682ed","5f7ea5d11be7219e3847d8687d745646b2c0d4ba"]
assert final[1]==combined[3] and final[3]==combined[2]
conflicts = (root / "1169/conflicts.paths").read_text().splitlines()
assert len(conflicts)==13 and all(path.startswith("dist/") for path in conflicts)
checks = {}
for name, n in [("1154/unit",20),("1154/browser/browser",2),("1169/unit",24),("1169/browser/browser",8),("1169/final/browser",32)]:
    rows = ElementTree.parse(root / (name+".junit.xml")).findall(".//testcase")
    assert len(rows)==n and all(not list(case) for case in rows)
    checks[name]=len(rows)
for stage,tree in [("browser",combined[1]),("final",final[0])]:
    folder = root / "1169" / stage
    assert (folder / "exit.txt").read_text().strip()=="0"
    for tier, edge in [("2k",2048),("4k",4096),("8k",8192)]:
        for w,h in ((512,512),(1024,768)):
            test = json.loads((folder / f"{tier}-{w}x{h}-wire.json").read_text())
            assert test["test_passed"] and test["revision"] == tree
            assert test["source_pixels"] == [w,h] and test["selected_dimensions"] == [edge,edge*h//w]
            assert test["selected_tier"]==tier
            (model,args),=test["actual_mock_http_posts"]
            assert model == "wavespeed-ai/image-upscaler" and args["target_resolution"]==tier
            assert "target_megapixels" not in args and args["image"].startswith("http://127.0.0.1:")
print(json.dumps(dict(base="b6d3407490e91311a8a18e9ef0ba7698e92748d3",after_1154_tree=first[1],after_1154_dist=first[2], pre_test_tree=combined[1], final_tree=final[0], final_src=final[1], final_tests=final[2], final_dist=final[3], generated_conflicts=len(conflicts), passed_checks_by_run=checks, final_upscale_posts=6, live_provider=False, full_gate=False),indent=2))
