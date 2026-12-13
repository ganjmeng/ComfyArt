"""Run the exact gate helper with fresh dependencies on two real filesystems."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


root = Path(__file__).resolve().parent
checkout = Path(sys.argv[1]).resolve()
library = checkout / "scripts" / "gate_lib.sh"


def module_tree(source):
    (source / ".bin").mkdir(parents=True)
    program = source / "rolldown.sh"
    program.write_text("#!/bin/sh\nprintf 'rolldown fixture OK\\n'\n")
    program.chmod(0o755)
    (source / ".bin" / "rolldown").symlink_to("../rolldown.sh")
    return program


def stage(source, target):
    target.mkdir()
    original = os.open(target, os.O_RDONLY)
    try:
        result = subprocess.run(
            ["bash", "-c", '. "$1"; gate_copy_node_modules "$2" "$3"', "gate", library, source, target],
            capture_output=True,
            text=True,
            check=True,
        )
        assert os.path.samestat(os.fstat(original), target.stat())
        return result
    finally:
        os.close(original)


with TemporaryDirectory(prefix="comfyart-gate-src-", dir="/dev/shm") as src_tmp, TemporaryDirectory(
    prefix="gate-cross-device-", dir=root
) as dst_tmp:
    source = Path(src_tmp) / "node_modules"
    outputs = Path(dst_tmp)
    program = module_tree(source)
    assert program.stat().st_dev != outputs.stat().st_dev
    print(f"source st_dev={program.stat().st_dev}, destination st_dev={outputs.stat().st_dev}")
    old = subprocess.run(["cp", "-al", source, outputs / "old"], capture_output=True, text=True)
    assert old.returncode != 0 and "Invalid cross-device link" in old.stderr, old.stderr
    assert not (outputs / "old" / ".bin" / "rolldown").exists()
    print(f"original cp -al exit={old.returncode}; linker diagnostic=Invalid cross-device link")
    dest = outputs / "new"
    new = stage(source, dest)
    print(new.stdout.strip())
    assert new.stderr == ""
    assert "copying dependencies" in new.stdout
    target_program = dest / program.name
    assert target_program.read_bytes() == program.read_bytes()
    executable_link = os.readlink(dest / ".bin" / "rolldown")
    assert executable_link == "../rolldown.sh"
    assert not target_program.samefile(program)
    verified = subprocess.run([dest / ".bin" / "rolldown"], check=True, capture_output=True, text=True)
    print(f"candidate copy exit={new.returncode}; destination inode retained; "
          f"relative symlink/executable worked: {verified.stdout.strip()}")
    same_device_source = outputs / "same-source"
    same_device_program = module_tree(same_device_source)
    same_device_target = outputs / "same-target"
    hardlink = stage(same_device_source, same_device_target)
    assert hardlink.stdout == "" and hardlink.stderr == ""
    assert (same_device_target / same_device_program.name).samefile(same_device_program)
    print("same-device candidate retained inode-identical hard link with no copy fallback")
