"""All image processing (Pillow / OpenCV / numpy). No Qt imports."""
import io, math, os, struct, zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

Image.MAX_IMAGE_PIXELS = 400_000_000

FORMATS = {"JPG": "JPEG", "JPEG": "JPEG", "PNG": "PNG", "WEBP": "WEBP", "BMP": "BMP",
           "TIFF": "TIFF", "TIF": "TIFF", "GIF": "GIF", "ICO": "ICO"}
EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp", "TIFF": ".tiff", "GIF": ".gif", "ICO": ".ico"}
READ_EXTS = {".jpg", ".jpeg", ".jpe", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".ico"}
FILTER_NAMES = ["None", "Sepia", "Invert", "Sharpen", "Emboss", "Edge enhance", "Warm", "Cool", "Soften"]


def norm_fmt(name: str) -> str:
    n = name.upper().lstrip(".")
    if n not in FORMATS:
        raise ValueError(f"Unsupported format: {name}")
    return FORMATS[n]


def fmt_from_path(path) -> str:
    try:
        return norm_fmt(Path(path).suffix)
    except ValueError:
        return "PNG"


def has_alpha(img) -> bool:
    return img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)


def real_transparency(img) -> bool:
    if img.mode != "RGBA":
        return False
    lo, _ = img.getchannel("A").getextrema()
    return lo < 250


def human(n) -> str:
    n = float(n)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.2f} {u}"
        n /= 1024


def carry(src, dst):
    for k in ("exif", "icc_profile", "dpi"):
        if k in src.info:
            dst.info[k] = src.info[k]
    return dst


# ---------------------------------------------------------------- IO
def validate_image(path):
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {p.name}")
    if p.suffix.lower() not in READ_EXTS:
        raise ValueError(f"Unsupported file type '{p.suffix or '(none)'}' for {p.name}")
    return p


def load_image(path):
    p = validate_image(path)
    try:
        with open(p, "rb") as f:                    # open() handles Bangla / unicode paths
            im = Image.open(f)
            im.load()
    except Exception as e:
        raise ValueError(f"Cannot read '{p.name}': {e}")
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if has_alpha(im) else "RGB")
    return im


def flatten(img, color=(255, 255, 255)):
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, tuple(color))
        bg.paste(img, mask=img.getchannel("A"))
        return carry(img, bg)
    return carry(img, img.convert("RGB"))


def quantize(img, colors):
    return img.convert("RGBA").quantize(colors, method=Image.Quantize.FASTOCTREE)


def encode(img, fmt, quality=90, png_level=9, exif=True, dpi=None, bg=(255, 255, 255),
           ico_sizes=None, tiff_comp="tiff_lzw", webp_lossless=False) -> bytes:
    fmt = norm_fmt(fmt)
    buf, kw = io.BytesIO(), {}
    ex = img.info.get("exif") if exif else None
    icc = img.info.get("icc_profile")
    if fmt == "JPEG":
        im = flatten(img, bg)
        kw = dict(quality=int(quality), optimize=True)
        if ex: kw["exif"] = ex
        if icc: kw["icc_profile"] = icc
    elif fmt == "PNG":
        im = img if img.mode in ("RGB", "RGBA", "P") else img.convert("RGBA")
        kw = dict(optimize=True, compress_level=int(png_level))
        if ex and img.mode != "P": kw["exif"] = ex
    elif fmt == "WEBP":
        im = img if img.mode in ("RGB", "RGBA") else img.convert("RGBA")
        kw = dict(quality=int(quality), method=4, lossless=bool(webp_lossless))
        if ex: kw["exif"] = ex
    elif fmt == "BMP":
        im = flatten(img, bg)
    elif fmt == "TIFF":
        if tiff_comp == "tiff_jpeg":
            im = flatten(img, bg)
            kw = dict(compression="tiff_jpeg", quality=int(quality))
        else:
            im = img if img.mode in ("RGB", "RGBA") else img.convert("RGBA")
            kw = dict(compression=None if tiff_comp == "none" else tiff_comp)
    elif fmt == "GIF":
        im = img.convert("RGBA") if has_alpha(img) else img.convert("RGB")
    elif fmt == "ICO":
        side = max(img.size)
        sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sq.paste(img.convert("RGBA"), ((side - img.width) // 2, (side - img.height) // 2))
        if side < 256:
            sq = sq.resize((256, 256), Image.LANCZOS)
        im = sq
        sizes = [s for s in (ico_sizes or [16, 32, 48, 64, 128, 256]) if s <= max(sq.size)]
        kw = dict(sizes=[(s, s) for s in sizes])
    if dpi and fmt in ("JPEG", "PNG", "TIFF", "BMP"):
        kw["dpi"] = (int(dpi), int(dpi))
    im.save(buf, format=fmt, **kw)
    return buf.getvalue()


def unique_path(folder, stem, ext):
    folder = Path(folder)
    p = folder / f"{stem}{ext}"
    n = 1
    while p.exists():
        p = folder / f"{stem} ({n}){ext}"
        n += 1
    return p


def safe_write(path, data: bytes):
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


# ---------------------------------------------------------------- size control
def fit_to_size(img, fmt, target, quality=90, png_level=9, exif=True, dpi=None, bg=(255, 255, 255),
                allow_downscale=True, tiff_comp="tiff_lzw", cancelled=lambda: False):
    """Iteratively approach `target` bytes. Never claims success unless size <= target."""
    fmt = norm_fmt(fmt)
    kw = dict(png_level=png_level, exif=exif, dpi=dpi, bg=bg, tiff_comp=tiff_comp)
    lossy = fmt in ("JPEG", "WEBP") or (fmt == "TIFF" and tiff_comp == "tiff_jpeg")

    def attempt(im):
        if lossy:
            d = encode(im, fmt, quality=95, **kw)
            if len(d) <= target: return d, 95, True
            best = encode(im, fmt, quality=1, **kw)
            if len(best) > target: return best, 1, False
            lo, hi = 1, 95
            while hi - lo > 1 and not cancelled():
                mid = (lo + hi) // 2
                d = encode(im, fmt, quality=mid, **kw)
                if len(d) <= target: lo, best = mid, d
                else: hi = mid
            return best, lo, True
        if fmt == "PNG":
            d = encode(im, fmt, **kw)
            if len(d) <= target: return d, None, True
            for c in (256, 192, 128, 96, 64, 48, 32, 16):
                if cancelled(): break
                d = encode(quantize(im, c), fmt, **kw)
                if len(d) <= target: return d, c, True
            return d, 16, False
        d = encode(im, fmt, quality=quality, **kw)
        return d, None, len(d) <= target

    d, q, ok = attempt(img)
    info = {"achieved": ok, "quality": q, "scale": 1.0, "note": ""}
    if not ok and allow_downscale and fmt not in ("ICO",):
        scale = max(0.1, math.sqrt(target / max(len(d), 1)) * 0.97)
        while scale >= 0.1 and not cancelled():
            im = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
            carry(img, im)
            d, q, ok = attempt(im)
            info.update(achieved=ok, quality=q, scale=scale)
            if ok: break
            scale *= 0.92
        if info["scale"] < 1: info["note"] = f"Image was scaled to {info['scale']*100:.0f}% to approach the target."
    if not info["achieved"]:
        info["note"] = (info["note"] + " Target size NOT reached; this is the smallest result found.").strip()
    return d, info


def pad_to_size(data: bytes, fmt: str, target: int):
    """Increase file size with harmless padding metadata (JPEG COM / PNG tEXt). Does NOT add quality."""
    fmt = norm_fmt(fmt)
    need = target - len(data)
    if need <= 0:
        return data, "File is already at or above the target size."
    if fmt == "JPEG" and data[:2] == b"\xff\xd8":
        i = 2
        while i + 4 <= len(data) and data[i] == 0xFF and 0xE0 <= data[i + 1] <= 0xEF:
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
        segs, rem = [], need
        while rem > 0:
            t = min(rem, 65537) if rem >= 5 else 5
            pay = t - 4
            segs.append(b"\xff\xfe" + struct.pack(">H", pay + 2) + b"\0" * pay)
            rem -= t
        return data[:i] + b"".join(segs) + data[i:], "Padded with comment segments."
    if fmt == "PNG" and data[-12:-8] == b"\x00\x00\x00\x00" and data[-8:-4] == b"IEND":
        body, iend, rem, chunks = data[:-12], data[-12:], need, []
        while rem > 0:
            t = min(rem, 4_000_000) if rem >= 16 else 16
            pay = b"pad\0" + b"\0" * (t - 12 - 4)
            chunks.append(struct.pack(">I", len(pay)) + b"tEXt" + pay +
                          struct.pack(">I", zlib.crc32(b"tEXt" + pay) & 0xFFFFFFFF))
            rem -= t
        return body + b"".join(chunks) + iend, "Padded with text chunks."
    return data, "Increasing file size is supported for JPEG and PNG only."


# ---------------------------------------------------------------- geometry
def resize_to(img, w, h, resample=Image.LANCZOS):
    w, h = max(1, int(round(w))), max(1, int(round(h)))
    return carry(img, img.resize((w, h), resample))


def resize_percent(img, pct, resample=Image.LANCZOS):
    return resize_to(img, img.width * pct / 100, img.height * pct / 100, resample)


def rotate_free(img, angle, fill=None):
    im = img.convert("RGBA")
    out = im.rotate(-angle, resample=Image.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
    if fill is not None:
        out = flatten(out, fill)
    return carry(img, out)


def perspective_correct(img, pts):
    import cv2
    p = np.array(pts, dtype=np.float32)
    s, d = p.sum(1), np.diff(p, axis=1).ravel()
    tl, br, tr, bl = p[np.argmin(s)], p[np.argmax(s)], p[np.argmin(d)], p[np.argmax(d)]
    w = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    h = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    if w < 4 or h < 4:
        raise ValueError("Selected corners are too close together.")
    M = cv2.getPerspectiveTransform(np.array([tl, tr, br, bl], np.float32),
                                    np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32))
    arr = np.asarray(img.convert("RGBA"))
    out = cv2.warpPerspective(arr, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT)
    return carry(img, Image.fromarray(out, "RGBA"))


def apply_ops(img, ops):
    """Non-destructive transform pipeline: ops = [('rot',90),('flip','h'),('free',angle,fill),('persp',[(nx,ny)*4])]"""
    for op in ops:
        k = op[0]
        if k == "rot":
            img = carry(img, img.rotate(-op[1], expand=True))
        elif k == "flip":
            img = carry(img, ImageOps.mirror(img) if op[1] == "h" else ImageOps.flip(img))
        elif k == "free":
            img = rotate_free(img, op[1], op[2])
        elif k == "persp":
            img = perspective_correct(img, [(x * img.width, y * img.height) for x, y in op[1]])
    return img


# ---------------------------------------------------------------- editing
def auto_enhance(im, clip=2.0):
    import cv2
    arr = cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2LAB)
    arr[..., 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8)).apply(arr[..., 0])
    return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_LAB2RGB))


EDIT_DEFAULTS = dict(brightness=0, contrast=0, saturation=0, sharpness=0, exposure=0, blur=0,
                     grayscale=False, bw=False, bw_threshold=128, filter="None", auto=False)


def apply_edits(img, p):
    alpha = img.getchannel("A") if img.mode == "RGBA" else None
    im = img.convert("RGB")
    if p.get("auto"): im = auto_enhance(im)
    if p.get("exposure"):
        arr = np.asarray(im, dtype=np.float32) * (2 ** (p["exposure"] / 50.0))
        im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    for key, enh in (("brightness", ImageEnhance.Brightness), ("contrast", ImageEnhance.Contrast),
                     ("saturation", ImageEnhance.Color)):
        if p.get(key): im = enh(im).enhance(max(0.0, 1 + p[key] / 100.0))
    if p.get("sharpness"): im = ImageEnhance.Sharpness(im).enhance(max(0.0, 1 + p["sharpness"] / 50.0))
    if p.get("blur"): im = im.filter(ImageFilter.GaussianBlur(p["blur"]))
    f = p.get("filter", "None")
    if f == "Sepia":
        a = np.asarray(im, dtype=np.float32)
        m = np.array([[.393, .769, .189], [.349, .686, .168], [.272, .534, .131]], np.float32)
        im = Image.fromarray(np.clip(a @ m.T, 0, 255).astype(np.uint8))
    elif f == "Invert": im = ImageOps.invert(im)
    elif f == "Sharpen": im = im.filter(ImageFilter.SHARPEN)
    elif f == "Emboss": im = im.filter(ImageFilter.EMBOSS)
    elif f == "Edge enhance": im = im.filter(ImageFilter.EDGE_ENHANCE_MORE)
    elif f == "Soften": im = im.filter(ImageFilter.SMOOTH_MORE)
    elif f in ("Warm", "Cool"):
        a = np.asarray(im, dtype=np.float32)
        a[..., 0] *= 1.12 if f == "Warm" else 0.9
        a[..., 2] *= 0.9 if f == "Warm" else 1.12
        im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if p.get("grayscale"): im = im.convert("L").convert("RGB")
    if p.get("bw"):
        t = int(p.get("bw_threshold", 128))
        im = im.convert("L").point(lambda v: 255 if v >= t else 0).convert("RGB")
    if alpha is not None: im.putalpha(alpha)
    return carry(img, im)


def enhance_photo(img, strength=50, denoise=False, cancelled=lambda: False):
    """Classical enhancement (CLAHE + unsharp). NOT generative AI."""
    import cv2
    alpha = img.getchannel("A") if img.mode == "RGBA" else None
    im = img.convert("RGB")
    if denoise:
        a = cv2.fastNlMeansDenoisingColored(np.asarray(im), None, 4, 4, 7, 15)
        im = Image.fromarray(a)
    im = auto_enhance(im, 1.0 + strength / 50.0)
    im = im.filter(ImageFilter.UnsharpMask(radius=1.5, percent=int(strength * 1.5), threshold=2))
    if alpha is not None: im.putalpha(alpha)
    return carry(img, im)


def upscale(img, factor):
    """Classical Lanczos upscale + mild sharpen. NOT AI super-resolution."""
    import cv2
    w, h = int(img.width * factor), int(img.height * factor)
    if w * h > 120_000_000:
        raise ValueError("Output would exceed 120 megapixels; choose a smaller factor.")
    arr = cv2.resize(np.asarray(img.convert("RGBA")), (w, h), interpolation=cv2.INTER_LANCZOS4)
    out = Image.fromarray(arr, "RGBA")
    rgb = out.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
    if img.mode == "RGBA": rgb.putalpha(out.getchannel("A"))
    return carry(img, rgb)


# ---------------------------------------------------------------- background removal helpers
def apply_mask(original, result_rgba):
    """Use the model's alpha mask on the ORIGINAL pixels (keeps full resolution / exact subject colours)."""
    a = result_rgba.getchannel("A")
    if a.size != original.size:
        a = a.resize(original.size, Image.LANCZOS)
    out = original.convert("RGB")
    out.putalpha(a)
    return carry(original, out)


def refine_edges(rgba, shrink=0, feather=0):
    import cv2
    if not shrink and not feather:
        return rgba
    a = np.asarray(rgba.getchannel("A"))
    if shrink:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * shrink + 1, 2 * shrink + 1))
        a = cv2.erode(a, k)
    if feather:
        a = cv2.GaussianBlur(a, (0, 0), feather)
    out = rgba.copy()
    out.putalpha(Image.fromarray(a))
    return out


def composite(subject, mode="transparent", color=(255, 255, 255), bg_image=None, original=None,
              blur=0, brightness=100, opacity=100, fit="fill", scale=100, ox=0, oy=0):
    """subject: RGBA. Returns RGBA. mode: transparent | color | image | blur."""
    subject = subject.convert("RGBA")
    if mode == "transparent":
        return subject
    W, H = subject.size
    if mode == "color":
        bg = Image.new("RGBA", (W, H), tuple(color) + (255,))
    else:
        src = bg_image if mode == "image" else original
        if src is None:
            return subject
        src = src.convert("RGB")
        if mode == "blur":
            bg = src.resize((W, H), Image.LANCZOS).convert("RGBA")
        else:
            sw, sh = src.size
            if fit == "stretch": k = None
            elif fit == "fit": k = min(W / sw, H / sh)
            else: k = max(W / sw, H / sh)
            k = (k * scale / 100.0) if k else None
            tw, th = (W, H) if k is None else (max(1, int(sw * k)), max(1, int(sh * k)))
            t = src.resize((tw, th), Image.LANCZOS)
            bg = Image.new("RGBA", (W, H), (0, 0, 0, 0) if fit == "fit" else (0, 0, 0, 255))
            bg.paste(t, ((W - tw) // 2 + int(ox / 100.0 * W), (H - th) // 2 + int(oy / 100.0 * H)))
        if blur:
            bg = bg.filter(ImageFilter.GaussianBlur(blur))
    if brightness != 100:
        rgb = ImageEnhance.Brightness(bg.convert("RGB")).enhance(brightness / 100.0)
        rgb = rgb.convert("RGBA"); rgb.putalpha(bg.getchannel("A")); bg = rgb
    if opacity < 100:
        bg.putalpha(bg.getchannel("A").point(lambda v: int(v * opacity / 100.0)))
    return Image.alpha_composite(bg, subject)


def hex_to_rgb(h):
    h = h.strip().lstrip("#")
    if len(h) == 3: h = "".join(c * 2 for c in h)
    if len(h) != 6: raise ValueError("Invalid HEX colour")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
