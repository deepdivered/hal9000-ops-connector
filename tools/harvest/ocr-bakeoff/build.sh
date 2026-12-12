#!/bin/sh
# Usage: sudo sh build.sh base|marker|docling   -> image harvest-ocr-<target>; writes versions to VERSIONS-<target>.txt
cd "$(dirname "$0")" || exit 1
T="$1"; [ -n "$T" ] || { echo "usage: build.sh base|marker|docling"; exit 2; }
docker build --target "$T" -f Dockerfile.bakeoff -t "harvest-ocr-$T" . || exit 1
docker run --rm --entrypoint sh "harvest-ocr-$T" -c 'python --version; pip list 2>/dev/null | grep -i -E "^(paddlepaddle|paddleocr|paddlex|mineru|onnxruntime|pdfplumber|pymupdf|camelot-py|ocrmypdf|torch|marker-pdf|surya-ocr|docling|opencv-python-headless|numpy) "; tesseract --version | head -1; gs --version' > "VERSIONS-$T.txt"
echo "BUILT harvest-ocr-$T"
