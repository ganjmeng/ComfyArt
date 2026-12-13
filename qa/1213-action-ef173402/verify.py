from pathlib import Path
import json,hashlib
from PIL import Image
root=Path(__file__).resolve().parent
digest=lambda data: hashlib.sha256(data).hexdigest()
tasks=set()
for stage in ['first','revision']:
    p=root/stage
    receipt,attempt,plan=(json.loads((p/(key+'.json')).read_text()) for key in ['receipt','attempt','plan'])
    assert receipt['status']=='completed'
    assert receipt['original_sha']==digest((p/'original.png').read_bytes())
    assert attempt['prompt_sha']==digest(plan['prompt'].encode())
    assert Image.open(p/'original.png').size==(1024,1024)
    assert receipt['task_sha'] not in tasks
    tasks.add(receipt['task_sha'])
    print(stage,receipt['original_sha'],attempt['price'],plan['usage'].get('cost'))
