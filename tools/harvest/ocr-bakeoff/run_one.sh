#!/bin/sh
# Usage: sudo sh run_one.sh TOOL FILE.pdf PAGE [note]    FILE is a path inside this folder (e.g. samples/x.pdf)
# Picks the right image, mounts this folder at /w and models at /models, runs as 1000:100, 6 CPUs, one tool at a time.
cd "$(dirname "$0")" || exit 1
TOOL="$1"; F="$2"; P="$3"; N="$4"
case "$TOOL" in marker) IMG=harvest-ocr-marker;; docling) IMG=harvest-ocr-docling;; pdfplumber|pymupdf|camelot|ocrmypdf) IMG=harvest-ocr-base;; *) echo "unknown tool"; exit 2;; esac
if docker ps --format '{{.Names}}' | grep -q -E '^(harvest-job|bakeoff-)'; then echo "BUSY: another harvest or bake-off container is running"; exit 3; fi
exec docker run --rm --name "bakeoff-$TOOL" --user 1000:100 --cpus 6 --memory "${HV_MEM:-16g}" --memory-swap "${HV_MEM:-16g}" --entrypoint python -e PYTHONWARNINGS=ignore \
  -v "$PWD":/w -v "$PWD/models":/models "$IMG" run_one.py "$TOOL" "$F" "$P" --note "$N"
