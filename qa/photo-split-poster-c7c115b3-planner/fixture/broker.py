"""Official DeepSeek-only broker. The app and browser never receive its secret or external routes."""
import http.server
import json
import os
from pathlib import Path
import re
import shlex
import secrets
import sys
import urllib.error
import urllib.request

OUT = Path(sys.argv[1])
AUTH = Path(os.environ['PHOTO_SPLIT_DEEPSEEK_AUTH_FILE'])
assert AUTH.stat().st_mode & 0o077 == 0 and AUTH.stat().st_uid == os.getuid()
with AUTH.open() as source:
    for line in source:
        match = re.fullmatch(r'(?:export )?DEEPSEEK_API_KEY\s*=\s*(.*)', line.strip())
        if match:
            [key] = shlex.split(match.group(1), comments=True)
            break
    else:
        raise SystemExit('Protected file lacks the DeepSeek assignment')
assert key and not key.isspace()

GRANT = secrets.token_urlsafe(24)
USAGE = ('prompt_tokens', 'completion_tokens', 'total_tokens', 'prompt_cache_hit_tokens', 'prompt_cache_miss_tokens')


class DenyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


upstream = urllib.request.build_opener(DenyRedirect)


def usage_receipt(body, mime):
    parts = ([line[6:] for line in body.splitlines() if line.startswith(b'data: ') and line[6:] != b'[DONE]']
             if 'text/event-stream' in mime else [body])
    for part in reversed(parts):
        try:
            packet = json.loads(part)
        except ValueError:
            continue
        usage = packet.get('usage') if isinstance(packet, dict) else None
        if isinstance(usage, dict):
            return {name: usage[name] for name in USAGE if type(usage.get(name)) is int}
    return None


class Broker(http.server.BaseHTTPRequestHandler):
    post_count = 0

    def do_POST(self):
        if (self.headers.get('X-Smoke-Grant') != GRANT
                or self.path not in ('/chat/completions', '/v1/chat/completions') or self.post_count >= 4):
            self.send_error(403)
            return
        length = int(self.headers.get('Content-Length') or '0')
        if not 0 < length < 512 * 1024:
            self.send_error(413)
            return
        raw = self.rfile.read(length)
        body = json.loads(raw)
        if body.get('model') != 'deepseek-flash':
            self.send_error(403)
            return
        type(self).post_count += 1
        self.forward(raw)

    def do_GET(self):
        if self.headers.get('X-Smoke-Grant') != GRANT or self.path not in ('/models', '/v1/models'):
            self.send_error(403)
            return
        self.forward(None)

    def forward(self, raw):
        req = urllib.request.Request('https://api.deepseek.com' + self.path, data=raw, method=self.command,
                                     headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        try:
            response = upstream.open(req, timeout=40)
        except urllib.error.HTTPError as error:
            response = error
        except OSError:
            self.send_error(502)
            return
        with response:
            body = response.read(8 * 1024 * 1024 + 1)
            mime, status = response.headers.get('Content-Type', 'application/json'), response.status
        if len(body) > 8 * 1024 * 1024:
            self.send_error(502)
            return
        with (OUT / 'planner-usage.jsonl').open('a') as log:
            log.write(json.dumps({'method': self.command, 'path': self.path, 'status': status,
                                  'usage': usage_receipt(body, mime) if self.command == 'POST' and status == 200 else None}) + '\n')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = http.server.HTTPServer(('127.0.0.1', 0), Broker)
(OUT / 'broker.sock-info').write_text(f'{server.server_port} {GRANT}\n')
server.serve_forever()
