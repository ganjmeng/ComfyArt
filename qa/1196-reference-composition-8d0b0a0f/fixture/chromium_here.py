from playwright.async_api import BrowserType

original = BrowserType.launch


async def local_chromium(self, *args, **kwargs):
    kwargs.setdefault("executable_path", "/usr/bin/chromium")
    return await original(self, *args, **kwargs)


BrowserType.launch = local_chromium
