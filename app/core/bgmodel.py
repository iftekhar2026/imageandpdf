"""Local model asset management for @imgly/background-removal (pinned data package from the npm registry).
Nothing is downloaded unless the user presses Install. Assets can also be bundled at build time
(app/web/data/resources.json present)."""
import base64, hashlib, json, shutil, tarfile, urllib.request
from pathlib import Path
from . import config

PKG = "@imgly/background-removal-data"
META_URL = f"https://registry.npmjs.org/{PKG}/{config.IMGLY_VERSION}"
MODELS = {"small": "Fast (smaller, lower quality)", "medium": "Balanced (recommended)"}


def data_dir():
    """Directory served at /data/ (contains resources.json) or None."""
    for d in (config.web_dir() / "data", config.models_dir()):
        if (d / "resources.json").is_file():
            return d
    return None


def bundled() -> bool:
    return (config.web_dir() / "data" / "resources.json").is_file()


def installed_models():
    d = data_dir()
    if not d:
        return []
    try:
        res = json.loads((d / "resources.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    for m in MODELS:
        r = res.get(f"/models/{m}")
        if r and all((d / c["hash"]).is_file() for c in r["chunks"]):
            out.append(m)
    return out


def is_installed(model="medium") -> bool:
    return model in installed_models()


def remove_installed():
    shutil.rmtree(config.models_dir(), ignore_errors=True)


def install(models, report, cancelled):
    """Download + verify + extract. report(fraction, text). Raises on failure/cancel."""
    report(0.0, "Contacting npm registry…")
    with urllib.request.urlopen(META_URL, timeout=30) as r:
        meta = json.load(r)
    url, integrity = meta["dist"]["tarball"], meta["dist"].get("integrity", "")
    tmp = config.user_dir() / "download"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    tgz = tmp / "data.tgz"
    sha = hashlib.sha512()
    with urllib.request.urlopen(url, timeout=60) as r, open(tgz, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0) or 1
        got = 0
        while True:
            if cancelled():
                raise RuntimeError("Cancelled")
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b); sha.update(b); got += len(b)
            report(min(0.85, 0.85 * got / total), f"Downloading… {got / 1048576:.0f} MB")
    if integrity.startswith("sha512-") and base64.b64encode(sha.digest()).decode() != integrity[7:]:
        raise RuntimeError("Downloaded file failed integrity check (sha512). Try again.")
    report(0.88, "Extracting…")
    out = tmp / "dist"
    with tarfile.open(tgz, "r:gz") as t:
        for m in t.getmembers():
            if m.isfile() and m.name.startswith("package/dist/") and ".." not in m.name:
                m.name = m.name[len("package/dist/"):]
                t.extract(m, out)
    res = json.loads((out / "resources.json").read_text(encoding="utf-8"))
    keep = {}
    for k, v in res.items():
        if "jsep" in k or "training" in k:          # GPU / training runtimes are not needed (CPU only)
            continue
        if k.startswith("/models/") and k.split("/")[-1] not in models:
            continue
        keep[k] = v
    needed = {c["hash"] for v in keep.values() for c in v["chunks"]}
    for f in out.iterdir():
        if f.name != "resources.json" and f.name not in needed:
            f.unlink()
    (out / "resources.json").write_text(json.dumps(keep), encoding="utf-8")
    dest = config.models_dir()
    shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(out), str(dest))
    shutil.rmtree(tmp, ignore_errors=True)
    report(1.0, "Model installed.")
