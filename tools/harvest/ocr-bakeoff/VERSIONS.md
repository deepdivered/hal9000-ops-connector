# OCR bake-off toolbox: pinned versions (2026-12-11)

Images (built FROM harvest-ocr, CPU only; the live harvest image is unchanged). Build with: sh build.sh base|marker|docling

## harvest-ocr-base
- Python 3.11.18
- numpy                     2.4.6
- ocrmypdf                  17.15.1
- pdfplumber                0.11.11
- pymupdf                   2.2
- tesseract 5.5.0
- 10.05.1

## harvest-ocr-marker
- Python 3.11.18
- numpy                     2.4.6
- ocrmypdf                  17.15.1
- pdfplumber                0.11.11
- pymupdf                   2.2
- torch                     2.15.0+cpu
- tesseract 5.5.0
- 10.05.1
- marker-pdf 2.2.1 (fast mode), surya-ocr 0.24.1

## harvest-ocr-docling
- Python 3.11.18
- camelot-py                2.2.0
- docling                   2.158.0
- numpy                     2.4.6
- ocrmypdf                  17.15.1
- opencv-python-headless    5.1.0.95
- pdfplumber                0.11.11
- pymupdf                   2.2
- torch                     2.15.0+cpu
- tesseract 5.5.0
- 10.05.1

Notes: Marker and Docling use separate images because each pins its own torch/transformers. Models cache in ./models (HF_HOME). Run one tool: sudo sh run_one.sh TOOL FILE PAGE. Check a table: validate_roll_table.py table.json d6|d20|d66|d100|2d6. Tests: python -m unittest test_validate_roll_table.

## OCR plan Step A (2026-12-11): new images, built with sh build.sh paddle|mineru
- harvest-ocr-paddle: paddlepaddle 3.3.1, paddleocr 3.8.0 (extra doc-parser, PP-StructureV3), paddlex 3.8.0, onnxruntime 1.32.0, numpy 2.3.5
- harvest-ocr-mineru: mineru 4.4.4 (extra pipeline), torch 2.15.0+cpu, onnxruntime 1.32.0
- Run: SKIP_ML=1 TOOLS_TEXT= TOOLS_OCR= TOOLS_PADDLE=ppstructure sh run_bake.sh (or TOOLS_MINERU=mineru). One tool per call.
- Backups of the earlier Dockerfile, build.sh, results.csv: hal9000-ops/backups/ocr-plan-step-a/
- 2026-12-11 results: ppstructure (mobile OCR models, oneDNN off, old engine mode; PP_FAST=1) born-digital 12/50, scanned 4/25, about 18 s/page. Failures are real misreads (e.g. 83-4 for 83-84), not parsing. MinerU 4.4.4 has a new CLI (parse, tiers, local server or remote mineru.net service, telemetry); the old mineru -p -o -b pipeline call no longer exists, so t_mineru in bakeoff.py does not work. Not run. Older 3.x or 2.x would be needed.
