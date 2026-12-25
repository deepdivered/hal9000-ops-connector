#!/bin/sh
# Runs every tool on the gold set, one at a time. Results: bake/results.csv, progress: bake/progress.log
cd "$(dirname "$0")" || exit 1
mkdir -p bake; LOG=bake/progress.log
[ -f bake/results.csv ] || echo "tool,group,item,label,rotation,seconds,pass,info" > bake/results.csv
run() { IMG=$1; shift; docker run --rm --name bakeoff-run --user 1000:100 --cpus 6 --memory "${HV_MEM:-16g}" --memory-swap "${HV_MEM:-16g}" --entrypoint python -e PYTHONWARNINGS=ignore -e LIMIT="${LIMIT:-999}" -e PP_MKLDNN="${PP_MKLDNN:-0}" -e PP_FAST="${PP_FAST:-0}" -e GROUP="${GROUP:-}" -v "$PWD":/w -v /portainer/Files/AppData/Config/mythic-atd-solo/extras:/extras:ro -v "$PWD/models":/models "$IMG" /w/bakeoff.py "$@" >> $LOG 2>&1; }
for t in ${TOOLS_TEXT-pdfplumber pymupdf camelot}; do run harvest-ocr-base $t tables; done
for t in ${TOOLS_OCR-tesseract tess4 rapidocr ocrmypdf}; do run harvest-ocr-base $t; done
for t in ${TOOLS_PADDLE-}; do run harvest-ocr-paddle $t $ONLYARG; done
for t in ${TOOLS_MINERU-}; do run harvest-ocr-mineru $t $ONLYARG; done
for t in ${TOOLS_DOCLING-}; do run harvest-ocr-docling $t $ONLYARG; done
[ -n "${SKIP_ML}" ] || { run harvest-ocr-marker marker; run harvest-ocr-docling docling; }
echo "BAKE ALL DONE $(date)" >> $LOG
