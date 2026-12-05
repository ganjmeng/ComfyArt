# Gate dependency staging across filesystems

Base `9db927553255a86a232e4efd698da977db7cac9e`. Final candidate `6b57fe7c10c0efcdbdb15f17a75aa5a054563d6a`.

When hard-link staging hits a filesystem boundary, the gate clears the partial contents of the directory it already owns and retries with an ordinary copy. It retains the directory inode during the retry, so another caller cannot claim the path between cleanup and copy. Hidden entries, partial hard links, and symbolic links are removed without touching the source or a symlink target. A terminal copy failure removes the gate-owned staging tree and exits before testing. The existing missing-Node behavior and test selection are unchanged.

| Check | Result |
| --- | --- |
| Full gate precheck file | 42 passed, zero skipped |
| Ownership control on `682fb1cab6c60e28424a52cf54c3eb99606a315a` | New check detected the old directory unlinked and replaced at the same path |
| Real Linux cross-filesystem replay | Original `cp -al` exited 1 with EXDEV; candidate successfully copied, kept the original staging inode, and executed the staged relative symlink |
| Real Linux same-filesystem control | File retained the source inode with no ordinary-copy fallback |
| Failed ordinary-copy control | Gate cleans its partial dependency tree and stops before TypeScript or pytest |

The real replay uses a fresh source under `/dev/shm` and an ordinary workspace destination. From this evidence directory run `python3 verify-cross-device.py /path/to/ComfyArt` with the candidate checked out. The test only creates disposable local files. Tests ran with the loopback-only connection guard and used no real providers.

[Full precheck log](precheck.log) · [Real cross-filesystem replay](real-cross-device.log) · [Prior-commit control](ownership-control.log) · [Replay script](verify-cross-device.py)
