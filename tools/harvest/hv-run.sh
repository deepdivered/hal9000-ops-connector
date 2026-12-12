#!/bin/sh
# hv-run.sh: run one harvest tool script from this folder inside the harvest-ocr image, then remove the container.
# Usage (needs sudo for Docker):  sudo sh hv-run.sh [-w] [-o OUTDIR] script.py [args...]
#   -w          mount extras read-write (default read-only)
#   -o OUTDIR   host folder mounted at /out (default: none)
# Inside the container: tools are at /t, books and harvest output at /extras. Runs as deepdivered (1000:100).
R=/portainer/Files/AppData/Config/mythic-atd-solo
MODE=ro; OUTV=""
while [ $# -gt 0 ]; do
  case "$1" in
    -w) MODE=rw; shift ;;
    -o) OUTV="-v $2:/out"; shift 2 ;;
    *) break ;;
  esac
done
S="$1"; shift
exec docker run --rm --user 1000:100 --entrypoint python -e PYTHONWARNINGS=ignore \
  -v "$R/extras:/extras:$MODE" -v "/portainer/Files/AppData/Config/hal9000-ops/tools/harvest:/t:ro" $OUTV harvest-ocr "/t/$S" "$@"
