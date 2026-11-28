# Third-party notices

| Component | Version | Licence | Notes |
|---|---|---|---|
| @imgly/background-removal | 1.4.5 | **GNU AGPL-3.0** (IMG.LY GmbH) – commercial licence available from IMG.LY | Local AI background removal (browser build, runs in a hidden Qt WebEngine page) |
| @imgly/background-removal-data | 1.4.5 | **GNU AGPL-3.0** (IMG.LY GmbH) | Model + ONNX Runtime WASM files. Downloaded by the user from npm, or bundled if you enable `bundle_ai_model` in the build |
| onnxruntime-web | via imgly | MIT | |
| PySide6 / Qt 6 (incl. QtWebEngine) | 6.12.0 | LGPL-3.0 / GPL (Qt) | Dynamically linked; QtWebEngine contains Chromium (BSD-style and other licences) |
| PyMuPDF | 2.2 | **GNU AGPL-3.0** (Artifex) – commercial licence available | PDF engine (merge/split/render/compress/encrypt…). Its dependencies pymupdf-layout / pymupdf4llm / onnxruntime are NOT bundled |
| pdf2docx | 0.5.13 | MIT (verified from the package metadata and its bundled LICENSE file) | PDF → Word. Depends on PyMuPDF (AGPL-3.0) |
| python-docx | 1.2.0 | MIT | |
| Tesseract OCR | user-installed (optional) | Apache-2.0 | Called as an external program; not shipped |
| Pillow | 13.0.0 | HPND | |
| opencv-python-headless | 5.0.0.93 | Apache-2.0 | |
| numpy | 2.5.4 | BSD-3-Clause | |
| PyInstaller | 6.22.3 | GPL-2.0 with bootloader exception | Build tool only |
| esbuild | 0.24.0 | MIT | Build tool only |

The full licence texts are in each package. CI writes `npm-licenses.txt` (test-logs artifact) for the npm dependencies.
You must verify these terms yourself before commercial distribution.
