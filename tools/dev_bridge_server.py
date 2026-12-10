"""Development only: lets the app's page run in a plain browser against the real engine.

    python tools/dev_bridge_server.py            (then: cd app && npm start, open http://127.0.0.1:4210)

POST /call {method, params} -> the bridge's answer; GET /file?path=... -> a picture inside the data folder.
It listens on 127.0.0.1 only, answers only to the dev page's origin and never serves a file outside the data folder.
It is not part of the installed app (which talks to the engine through Tauri) and must not be exposed.
"""
from __future__ import annotations

import json
import threading
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from repertica_instagram.gui_bridge import Bridge        # noqa: E402
from repertica_instagram.service import Service          # noqa: E402

PORT = 4777
ORIGINS = {'http://127.0.0.1:4210', 'http://localhost:4210'}
LOCK = threading.Lock()      # one request at a time, like the real bridge
TYPES = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.mp4': 'video/mp4', '.mov': 'video/quicktime'}


def make_handler(bridge: Bridge, base: Path):
    class Handler(BaseHTTPRequestHandler):
        def _cors(self):
            origin = self.headers.get('Origin', '')
            if origin in ORIGINS:
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Access-Control-Allow-Headers', 'Content-Type')

        def _send(self, code: int, body: bytes, kind: str):
            self.send_response(code)
            self._cors()
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header('Access-Control-Allow-Methods', 'POST, GET, OPTIONS')
            self.end_headers()

        def do_POST(self):
            if urlparse(self.path).path != '/call':
                return self._send(404, b'', 'text/plain')
            raw = self.rfile.read(int(self.headers.get('Content-Length', '0') or 0))
            try:
                request = json.loads(raw)
            except ValueError:
                return self._send(400, b'{}', 'application/json')
            with LOCK:
                reply = bridge.handle({'id': 1, 'method': request.get('method'), 'params': request.get('params') or {}})
            self._send(200, json.dumps(reply, ensure_ascii=False).encode('utf-8'), 'application/json')

        def do_GET(self):
            url = urlparse(self.path)
            if url.path != '/file':
                return self._send(404, b'', 'text/plain')
            wanted = Path(parse_qs(url.query).get('path', [''])[0]).resolve()
            if base not in wanted.parents or wanted.suffix.lower() not in TYPES or not wanted.is_file():
                return self._send(404, b'', 'text/plain')
            data, kind = wanted.read_bytes(), TYPES[wanted.suffix.lower()]
            asked = self.headers.get('Range', '')
            if not asked.startswith('bytes='):
                return self._send(200, data, kind)
            first, _, last = asked[6:].partition('-')
            start = int(first or 0)
            end = min(int(last) if last else len(data) - 1, len(data) - 1)
            self.send_response(206)
            self._cors()
            self.send_header('Content-Type', kind)
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Length', str(end - start + 1))
            self.end_headers()
            self.wfile.write(data[start:end + 1])

        def log_message(self, *args):
            pass

    return Handler


def main() -> None:
    service = Service()
    base = service.store.base.resolve()
    print(f'Ponte di sviluppo su http://127.0.0.1:{PORT} - dati: {base}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', PORT), make_handler(Bridge(service), base)).serve_forever()


if __name__ == '__main__':
    main()
