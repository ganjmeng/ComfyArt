"""HTTP MCP server configuration for the app's ACP providers."""


def http_mcp_servers(name: str, url: str, headers: dict[str, str]) -> list[dict]:
    if not url:
        return []
    return [{"type": "http", "name": name, "url": url,
             "headers": [{"name": key, "value": value} for key, value in headers.items()]}]
