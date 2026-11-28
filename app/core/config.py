"""Paths, settings and session state (no heavy imports)."""
import atexit, json, os, shutil, sys, tempfile, time
from pathlib import Path

APP_NAME = "PDF & Image Toolbox Professional"
APP_ID = "PDFImageToolbox"
VERSION = "2.0.0"
IMGLY_VERSION = "1.4.5"          # library AND data package are pinned to the same version


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def web_dir() -> Path:
    if frozen():
        return Path(sys._MEIPASS) / "web"
    return Path(__file__).resolve().parents[1] / "web"


def user_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    p = Path(base) / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    return user_dir() / "models" / f"imgly-{IMGLY_VERSION}"


_session_tmp = None


def temp_dir() -> Path:
    """Safe per-session temp directory, removed on exit."""
    global _session_tmp
    if _session_tmp is None:
        _session_tmp = Path(tempfile.mkdtemp(prefix="pit_"))
        atexit.register(lambda: shutil.rmtree(_session_tmp, ignore_errors=True))
    return _session_tmp


DEFAULTS = {
    "theme": "dark",
    "output_dir": "",
    "bg_model": "medium",          # imgly 1.4.x models: small (fast) | medium (better)
    "bg_max_side": 2500,           # longest side sent to the AI model (RAM safety); mask is re-applied to the full-res original
    "jpeg_quality": 90,
    "keep_exif": True,
    "recent": [],
    "recent_colors": [],
    "provider": {"url": "", "model": "", "key_env": ""},
    "tesseract_path": "",
}


class Settings:
    def __init__(self):
        self.path = user_dir() / "settings.json"
        self.data = json.loads(json.dumps(DEFAULTS))
        try:
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))
        except Exception:
            pass

    def get(self, k, default=None):
        return self.data.get(k, default)

    def set(self, k, v):
        self.data[k] = v
        self.save()

    def save(self):
        try:
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def add_recent(self, path, kind="file"):
        path = str(path)
        r = [x for x in self.data["recent"] if x["path"] != path]
        r.insert(0, {"path": path, "kind": kind, "ts": int(time.time())})
        self.data["recent"] = r[:60]
        self.save()

    def add_color(self, hexcol):
        c = [x for x in self.data["recent_colors"] if x.lower() != hexcol.lower()]
        c.insert(0, hexcol.upper())
        self.data["recent_colors"] = c[:12]
        self.save()


settings = Settings()
