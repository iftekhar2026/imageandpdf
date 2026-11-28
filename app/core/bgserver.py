"""Tiny 127.0.0.1-only HTTP server used by the hidden browser page that runs @imgly/background-removal."""
import json, mimetypes, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from . import bgmodel, config

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("text/javascript", ".js")
import os
COI = os.environ.get("PIT_COI", "0") == "1"   # cross-origin isolation (multi-threaded WASM)


class BgServer:
    def __init__(self, on_event):
        self.jobs, self.on_event = {}, on_event
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _send(self, code, body=b"", ctype="application/octet-stream"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                if COI: self.send_header("Cross-Origin-Opener-Policy", "same-origin")      # enables multi-threaded WASM
                if COI: self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
                if COI: self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                try:
                    self.end_headers()
                    self.wfile.write(body)
                except (ConnectionError, OSError):      # browser aborted the request; harmless
                    pass

            def _file(self, root, rel):
                if root is None: return self._send(404)
                p = (Path(root) / rel).resolve()
                if Path(root).resolve() not in p.parents or not p.is_file(): return self._send(404)
                self._send(200, p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream")

            def do_GET(self):
                path = self.path.split("?")[0]
                if path.startswith("/job/"):
                    _, _, jid, what = path.split("/", 3)
                    d = outer.jobs.get(jid)
                    return self._send(200, d) if d is not None and what == "input" else self._send(404)
                if path.startswith("/data/"):
                    return self._file(bgmodel.data_dir(), path[6:])
                self._file(config.web_dir(), path.lstrip("/") or "bg.html")

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                parts = self.path.split("/")
                if len(parts) == 4 and parts[1] == "job":
                    outer.on_event(parts[2], parts[3], body)
                    return self._send(200, b"ok")
                self._send(404)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
