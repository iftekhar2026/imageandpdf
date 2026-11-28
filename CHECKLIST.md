# Development checklist – v2.0 (Image Toolbox + PDF Toolbox)

Legend: ✅ implemented and covered by the automated self-test (Python source AND a PyInstaller-frozen *Linux* build, offscreen) ·
🟡 implemented, covered only by code review / manual use · ⬜ not done.
**Nothing has been run on real Windows yet** – the first Windows run is the GitHub Actions build (it self-tests the compiled EXE).

## Core
- ✅ Compress JPG/JPEG/PNG/WebP/TIFF, quality slider, target size (iterative, honest "not reached"), before/after, % saved
- ✅ Batch compress
- ✅ Resize by pixels / % / presets (incl. passport & ID) / DPI, aspect lock; batch resize
- ✅ Interactive crop (drag box + handles, aspect lock, zoom, pan, rotate while cropping, live preview, all listed ratios and presets)
- ✅ Format converter JPG/JPEG/PNG/WebP/BMP/TIFF/GIF(static)/ICO, transparency preserved where supported; batch convert
- ✅ Rotate 90/180/270, free rotation, flip H/V, perspective correction (non-destructive, rendered at save); batch rotate
- ✅ Image editor: brightness, contrast, saturation, sharpness, exposure, grayscale, B&W, blur, filters, auto-enhance, undo/redo/reset (non-destructive)
- ✅ Size controller: target KB/MB, reduce, increase (padding, JPEG/PNG only – with the quality disclaimer), dimensions, PNG level
## AI
- ✅ @imgly/background-removal 1.4.5 running locally (hidden QtWebEngine page + 127.0.0.1 server, no CDN, no upload); verified end-to-end on Linux (source + frozen build)
- ✅ Model manager: install on demand with progress + SHA-512 check, cached locally, offline use afterwards, remove; optional bundling in CI
- ✅ Original-resolution result: model alpha mask applied to the ORIGINAL pixels
- ✅ Background editor: 13 colour presets, picker, HEX, RGB, recent colours, opacity, transparent/white/custom export, custom image (fit/fill/stretch, scale, reposition), blur, brightness, edge shrink/soften, 4-way comparison
- ✅ Batch background removal (sequential, cancel)
- 🟡 Enhance + upscale – classical (CLAHE/unsharp/Lanczos), clearly labelled as not generative AI
- 🟡 Generative (portrait / dress / style): generic user-configured HTTP adapter, no keys stored; **not tested against any real provider**
## App
- ✅ Dashboard, sidebar, dark/light theme, drag & drop, recent files, settings, about
- ✅ Bangla filenames, never overwrite (unique names + confirm), originals untouched, EXIF kept by default
- 🟡 Performance on an i5-4th-gen / 8 GB machine: lazy model loading, single-image AI queue, size cap for AI input – **not measured on that hardware**
## Delivery
- ✅ GitHub Actions: windows-latest → folder build, Inno Setup installer, portable ZIP, optional single-file EXE, EXE self-test logs
- ⬜ Code signing (not signed → Windows SmartScreen will warn)


## Phase 2 – PDF Toolbox (all ✅ = covered by `selftest_pdf.py` with real PDFs incl. Bangla folder/file names, source + frozen Linux build)
- ✅ Merge · ✅ Split (5 modes + range parser/validation) · ✅ Compress (levels, custom, metadata removal, estimate, never returns a bigger file)
- ✅ Image→PDF (all page sizes/orientations/margins/fit/fill/original/alignment/one-per-PDF, multi-page TIFF) · ✅ PDF→Image (JPG/JPEG/PNG/TIFF, DPI, ranges)
- ✅ PDF→Word (text verified in DOCX; warnings shown) · ✅ Scanned PDF → OCR text DOCX (verified with Tesseract on Linux)
- ✅ Page manager (assemble: insert/delete/duplicate/reorder/rotate) · ✅ Size controller (reduce, exact increase, impossible target reported as NOT reached)
- ✅ Watermark text/image/preview/all positions · ✅ Visual signature (+ white→transparent) · ✅ Password protect (AES-256), wrong-password handling, unlock
- ✅ Page numbering · ✅ Metadata view/edit/remove · ✅ Extract text · ✅ Searchable PDF (OCR) · ✅ Preview · ✅ Print pipeline (to a PDF file)
- ✅ Originals never modified, no `.part` leftovers · ✅ Phase 1 tests (image tools, AI background removal) still pass
- 🟡 Real printer output, Windows print dialog, Windows Tesseract path detection (CI installs Tesseract via choco and runs the OCR test there)
- 🟡 Performance of PDF tools on an i5-4th-gen / 8 GB PC (pages are processed one at a time; not measured on that hardware)
- ⬜ Digital (cryptographic) signatures, form filling, redaction – not in scope
