# PDF & Image Toolbox Professional – v2.0 (Image Toolbox + PDF Toolbox)

Windows 10/11 (64-bit) desktop app: **Python + PySide6** UI, **Pillow + OpenCV** processing, **@imgly/background-removal** (local AI) for background removal,
**PyMuPDF** (+ pdf2docx, optional Tesseract OCR) for PDF, **PyInstaller** for the EXE. One application, two toolboxes.

> The EXE is built by GitHub's Windows servers (free), not on your PC and not in this chat's Linux sandbox.
> Nothing here was run on real Windows by the author of this package – the workflow's self-test of the compiled EXE is the first real Windows test. Read its log.
> What WAS verified: the full self-test (25 checks: image tools, AI background removal, all PDF tools, GUI tabs, print pipeline, OCR) passes both from source and in a PyInstaller-frozen **Linux** build.
> v2.0 also fixes a Phase-1 packaging bug: `requirements.txt` pinned a Pillow version that does not exist on PyPI (CI would have failed).

## 1. Get the EXE (no programming needed)

1. Create a free account at <https://github.com> and click **New repository** (name e.g. `pdf-image-toolbox`, **Private** is fine) → **Create repository**.
2. On the new repository page click **uploading an existing file**. Unzip this project on your PC, open the unzipped folder, select **everything inside it**
   (including the hidden `.github` folder – if you can't see it, enable "Hidden items" in File Explorer → View) and drag it into the browser. Click **Commit changes**.
   *(Easier alternative: install "GitHub Desktop", add the folder, and Publish.)*
3. Open the **Actions** tab. If asked, click **"I understand my workflows, enable them"**. The build **starts automatically** (or choose
   *Build Windows EXE* → **Run workflow**). It takes about 15–25 minutes.
4. When it shows a green ✔, open that run and scroll to **Artifacts**:
   - **1-Installer-Setup-EXE** → `PDF_Image_Toolbox_Professional_Setup.exe` (recommended; installs for your user, no admin rights)
   - **2-Portable-ZIP** → unzip, run `PDF_Image_Toolbox_Professional\PDF_Image_Toolbox_Professional.exe`
   - **3-SingleFile-EXE** (only if you ticked *single_file*; slow to start because it unpacks ~300 MB on every launch)
   - **test-logs** → `selftest-exe.txt` shows the tests that ran against the compiled EXE.
5. A red ✖ means a step failed: open the failed step, copy its last ~40 lines and send them to me.

Windows SmartScreen / antivirus may warn because the EXE is not code-signed ("More info → Run anyway"). That is expected for unsigned PyInstaller apps.

## 2. PDF Toolbox (new in v2.0)
Sidebar → **PDF Tools** (or the PDF TOOLBOX cards on the Dashboard). Everything is local; originals are never modified or overwritten (outputs get new names like `file_compressed.pdf`, `file (1).pdf`).

| Tool | What it does |
|---|---|
| Merge | drag & drop, reorder, remove, preview, merge into one PDF |
| Split | every page · every N pages · custom ranges · selected pages → separate files or ONE file (click thumbnails to select) |
| Compress | Low / Medium / High / Custom: downsample + re-encode embedded images, optional metadata removal; shows original, final, % saved, and an estimate |
| Image → PDF | JPG/PNG/WebP/BMP/TIFF (multi-page TIFF too); A4/A3/Letter/Legal/custom/image-size, portrait/landscape/auto, margins, fit/fill/original, alignment, reorder, one PDF or one per image |
| PDF → Image | JPG/JPEG/PNG/TIFF, all/selected pages, 72–600 DPI, quality |
| PDF → Word | via pdf2docx; warns that complex layouts are best-effort; scanned PDFs → OCR text (needs Tesseract) |
| Page Manager | thumbnail workspace: add/insert PDFs before/after, delete, duplicate, extract, drag to reorder, rotate page/all, save as new PDF |
| Size Controller | target KB/MB (reduce by DPI/quality steps, or increase by padding), manual DPI/quality, estimate, honest "NOT reached" reporting |
| Watermark | text/image/logo, custom font file, size, colour, opacity, rotation, 9 positions + diagonal, all/selected pages, live preview |
| Signature | import PNG/JPG (white → transparent), drag/resize/rotate on the page, selected pages. **Visual image only – NOT a cryptographic digital signature** |
| Protect / Unlock | AES-256 password (+permissions); unlock a copy of a file *you are authorised to open* (password required) |
| Page Numbers · Metadata · Text and OCR · Preview and Print | custom format/position · view/edit/remove metadata · extract text / searchable PDF · read and print |

**OCR (optional):** install Tesseract once – e.g. in PowerShell `winget install UB-Mannheim.TesseractOCR` (or `choco install tesseract`).
The app finds it automatically (or set the path in Settings). For Bangla download `ben.traineddata` from the tessdata project into Tesseract's `tessdata` folder, then use language `eng+ben`.
Passwords you type are used in memory only and are never saved or logged.

## 3. First use of AI background removal
*AI Image Tools → AI Background Removal → Model manager… → Download and install* (about 130 MB download (about 170 MB on disk), once, from the official npm registry, integrity-checked).
After that it works fully offline (turn off Wi-Fi to test). Nothing is downloaded unless you press the button.
Optional: run the workflow manually with **bundle_ai_model** ticked to ship the model inside the installer (see Licensing).

Performance note: the AI runs on the CPU in single-threaded WebAssembly. On an old i5 expect from a few seconds to about a minute per photo (not measured on your PC).
Use the *Fast* model for speed. Large photos are downscaled to 2500 px (Settings) for the AI step only; the transparent PNG keeps the original resolution.

## 4. Licensing – read before distributing
`@imgly/background-removal` and its model data are **GNU AGPL-3.0** (IMG.LY also sells a commercial licence). Using the app privately is fine;
**distributing or selling the app (especially with the model bundled) carries AGPL obligations** (e.g. offering the complete source) unless you buy a commercial licence.
Get proper legal/licence advice before commercial distribution. **PyMuPDF is AGPL-3.0 (Artifex also sells commercial licences)**; pdf2docx 0.5.13 is MIT (verified from its package metadata and bundled LICENSE file). Because of imgly and PyMuPDF, treat the whole application as AGPL-licensed if you distribute it. Details: `THIRD_PARTY_NOTICES.md`.

## 5. Honest limitations
- "Increase file size" only pads JPEG/PNG with harmless metadata – it cannot add quality.
- Target sizes are *approached*; if not reachable the app says so (e.g. PNG photos can't always be made small without scaling/colour reduction).
- Enhance / upscale are classical algorithms, not generative AI. Portrait edit / dress change / style change need a model you provide (local server or hosted API); the adapter is generic and untested against real services.
- PDF → Word is best-effort (columns, forms, odd fonts and scanned pages may not match); the conversion itself cannot be cancelled once started.
- PDF compression leaves images with transparency untouched, and cannot shrink text/vector-only PDFs much. Size Controller reduces in coarse steps, so the result can land well below the target.
- PDF size *increase* adds an unused data object (valid PDF, no quality gain). Visual signatures have no legal/cryptographic value.
- Printing renders pages at 200 DPI through the Windows print dialog (tested here only by printing to a PDF file).
- GIF output is a static frame. ICO sizes up to 256 px.
- Unsigned EXE. Installed size is large (~400–600 MB) because it embeds Chromium (QtWebEngine) to run the imgly JavaScript library locally.

## 6. Project layout
```
app/core/   imageops.py (image processing) · pdfops.py (all PDF logic) · batch.py · bgmodel.py (model download/cache) · bgserver.py + bgservice.py (local AI engine host) · config.py
app/ui/     pdf_tools.py · pdf_widgets.py · main_window.py · image_tools.py · ai_tools.py · batch_page.py · pages.py · widgets.py · tooltab.py · theme.py
app/web/    bg.html + bg.bundle.js (built from web_src/bg.js by `npm run build:web`)
app/selftest.py + selftest_pdf.py   headless tests (also run against the compiled EXE: --selftest)
PDF_Image_Toolbox.spec   PyInstaller · tools/installer.iss  Inno Setup · .github/workflows/build-windows.yml  CI
```
Run from source (developers): `pip install -r requirements.txt && npm ci && npm run build:web && python run_app.py`

