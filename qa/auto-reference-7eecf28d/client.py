"""One local session, one operator. Usage: client.py SESSION list|describe|TOOL [JSON]."""
import json
from pathlib import Path
import sys
import time

session = Path(sys.argv[1]).resolve()
action = sys.argv[2]
def wait(path):
    for _ in range(1800):
        if path.exists():
            return json.loads(path.read_text())
        time.sleep(0.1)
    raise TimeoutError(path)

tools = wait(session / "tools.json")
if action == "list":
    print(list(tools))
elif action == "describe":
    print(json.dumps(tools[sys.argv[3]], ensure_ascii=False))
else:
    if action not in tools and action != "finish":
        raise ValueError(action)
    i = len(list(session.glob("request-*.json")))
    if i and not (session / f"reply-{i-1}.json").exists():
        raise RuntimeError("previous call pending")
    tmp = session / "next.tmp"
    tmp.write_text(json.dumps({"name":action,"arguments":json.loads(sys.argv[3]) if len(sys.argv)>3 else {}}))
    tmp.rename(session / f"request-{i}.json")
    print(json.dumps(wait(session / f"reply-{i}.json"),ensure_ascii=False))
