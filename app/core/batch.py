"""Batch operations (pure functions; the UI runs them in a worker thread)."""
from pathlib import Path
from . import imageops as io_

OPS = ["Compress", "Resize", "Convert format", "Rotate / Flip", "Remove background"]


def run_item(op, path, outdir, o, cancelled=lambda: False):
    """Process one file, return output Path. Never overwrites: uses unique names."""
    path = Path(path)
    img = io_.load_image(path)
    stem = path.stem
    keep = o.get("keep_exif", True)
    if op == "Compress":
        fmt = o["format"] if o["format"] != "Same" else io_.fmt_from_path(path)
        if o["mode"] == "target":
            data, info = io_.fit_to_size(img, fmt, int(o["target_kb"] * 1024), exif=keep, cancelled=cancelled,
                                         allow_downscale=o.get("downscale", False))
        else:
            data = io_.encode(img, fmt, quality=o["quality"], exif=keep)
        out = io_.unique_path(outdir, stem + "_compressed", io_.EXT[fmt])
    elif op == "Resize":
        if o["mode"] == "percent": img2 = io_.resize_percent(img, o["percent"])
        elif o["keep_ratio"]:
            k = min(o["w"] / img.width, o["h"] / img.height)
            img2 = io_.resize_to(img, img.width * k, img.height * k)
        else: img2 = io_.resize_to(img, o["w"], o["h"])
        fmt = o["format"] if o["format"] != "Same" else io_.fmt_from_path(path)
        data = io_.encode(img2, fmt, quality=o["quality"], exif=keep, dpi=o.get("dpi"))
        out = io_.unique_path(outdir, stem + "_resized", io_.EXT[fmt])
    elif op == "Convert format":
        fmt = io_.norm_fmt(o["format"])
        data = io_.encode(img, fmt, quality=o["quality"], exif=keep)
        out = io_.unique_path(outdir, stem, io_.EXT[fmt])
        if out.resolve() == path.resolve():
            out = io_.unique_path(outdir, stem + "_converted", io_.EXT[fmt])
    elif op == "Rotate / Flip":
        ops = []
        if o["angle"]: ops.append(("rot", o["angle"]))
        if o.get("flip_h"): ops.append(("flip", "h"))
        if o.get("flip_v"): ops.append(("flip", "v"))
        img2 = io_.apply_ops(img, ops)
        fmt = io_.fmt_from_path(path)
        data = io_.encode(img2, fmt, quality=o["quality"], exif=keep)
        out = io_.unique_path(outdir, stem + "_rotated", io_.EXT[fmt])
    else:
        raise ValueError(f"Unknown operation {op}")
    io_.safe_write(out, data)
    return out
