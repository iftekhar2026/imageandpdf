"""Qt-side background-removal service: hidden QWebEnginePage + local server, lazy-started on first use."""
import json, uuid
from collections import deque
from PySide6.QtCore import QObject, Signal, QUrl


class BgService(QObject):
    progress = Signal(str, float, str)    # job id, 0..1, label
    finished = Signal(str, bytes)         # job id, PNG bytes (RGBA)
    failed = Signal(str, str)
    _evt = Signal(str, str, bytes)        # internal: server thread -> Qt thread

    def __init__(self):
        super().__init__()
        self.server = self.page = None
        self.ready = False
        self.queue, self.current, self.cancelled = deque(), None, set()
        self._evt.connect(self._on_event)

    # -- public API
    def submit(self, data: bytes, model: str) -> str:
        jid = uuid.uuid4().hex[:12]
        self.queue.append((jid, data, model))
        self._ensure()
        self._pump()
        return jid

    def cancel(self, jid=None):
        ids = [jid] if jid else [j for j, _, _ in self.queue] + ([self.current] if self.current else [])
        self.cancelled.update(ids)
        self.queue = deque(x for x in self.queue if x[0] not in self.cancelled)

    # -- internals
    def _ensure(self):
        if self.page:
            return
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from .bgserver import BgServer
        self.server = BgServer(lambda j, k, b: self._evt.emit(j, k, b))
        self.profile = QWebEngineProfile(self)                 # off-the-record: nothing cached on disk
        self.page = QWebEnginePage(self.profile, self)
        self.page.loadFinished.connect(self._loaded)
        self.page.load(QUrl(f"http://127.0.0.1:{self.server.port}/bg.html"))

    def _loaded(self, ok):
        self.ready = ok
        if not ok:
            self._fail_all("Could not start the local AI engine page.")
        self._pump()

    def _fail_all(self, msg):
        for j, _, _ in list(self.queue):
            self.failed.emit(j, msg)
        self.queue.clear()

    def _pump(self):
        if not self.ready or self.current or not self.queue:
            return
        jid, data, model = self.queue.popleft()
        self.current = jid
        self.server.jobs[jid] = data
        self.progress.emit(jid, 0.02, "Starting AI engine…")
        self.page.runJavaScript(f"window.runJob({json.dumps(jid)}, {json.dumps(model)})")

    def _done(self, jid):
        self.server.jobs.pop(jid, None)
        self.cancelled.discard(jid)
        self.current = None
        self._pump()

    def _on_event(self, jid, kind, body):
        if jid != self.current:
            return
        if jid in self.cancelled:
            return self._done(jid)
        if kind == "progress":
            try:
                p = json.loads(body); key, cur, tot = p["key"], p["current"], max(p["total"], 1)
            except Exception:
                return
            if key.startswith("fetch"):
                self.progress.emit(jid, 0.05 + 0.3 * cur / tot, "Loading local model…")
            else:
                f = {"decode": 0.4, "inference": 0.7, "mask": 0.9}.get(key.split(":")[-1], 0.5)
                self.progress.emit(jid, f, "Removing background…")
        elif kind == "result":
            self.finished.emit(jid, body); self._done(jid)
        elif kind == "error":
            self.failed.emit(jid, body.decode("utf-8", "replace")); self._done(jid)


_svc = None


def service() -> BgService:
    global _svc
    if _svc is None:
        _svc = BgService()
    return _svc
