"""Shared ComfyUI upload behavior for the local browser test hosts."""
from itertools import count
from pathlib import Path

from aiohttp import web


async def upload_image(request, base):
    form = await request.post()
    image = form["image"]
    sub = form.get("subfolder", "")
    kind = form.get("type", "input")
    folder = Path(base) / kind / sub
    folder.mkdir(parents=True, exist_ok=True)
    source = Path(image.filename)
    data = image.file.read()
    overwrite = form.get("overwrite") in ("true", "1")
    # Keep the original URL stable when a later reference has the same basename.
    for index in count():
        name = source.name if not index else f"{source.stem} ({index}){source.suffix}"
        path = folder / name
        if not path.exists() or overwrite:
            path.write_bytes(data)
            break
        if path.read_bytes() == data:
            break
    return web.json_response({"name": name, "subfolder": sub, "type": kind})
