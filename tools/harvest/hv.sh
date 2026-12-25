#!/bin/bash
# Harvest job control, called by the hal9000 connector (harvest_start / harvest_stop). Run with sudo.
# Usage: hv.sh start <folder inside extras | list.txt inside extras> [redo] [noindex] [monsters]
#        hv.sh stop
R=/portainer/Files/AppData/Config/mythic-atd-solo
case "$1" in
  start)
    shift; T="$1"; shift
    case "$T" in ""|/*|*..*) echo "REFUSED: target must be a folder or list inside extras"; exit 2;; esac
    [ -e "$R/extras/$T" ] || { echo "NOT FOUND: extras/$T"; exit 2; }
    if docker ps --format '{{.Names}}' | grep -qxE 'harvest-job|harvest-docling|harvest-tables|harvest-index' || pgrep -f hv_after.py >/dev/null; then echo "BUSY: a harvest job is already running (harvest_status shows it)"; exit 3; fi
    if [ -z "$HV_NOWAIT" ] && /portainer/Files/AppData/Config/hal9000-ops/tools/harvest/edits_busy.sh; then
      pgrep -f hvqueued >/dev/null && { echo "BUSY: a harvest is already queued, waiting for a video/sound edit"; exit 3; }
      nohup setsid env HV_NOWAIT=1 bash -c ': hvqueued; while /portainer/Files/AppData/Config/hal9000-ops/tools/harvest/edits_busy.sh; do sleep 30; done; exec "$0" start "$@"' "$0" "$T" "$@" >> "$R/extras/harvest/_job.queue.log" 2>&1 < /dev/null &
      echo "QUEUED: a video/sound edit is running; harvest of extras/$T starts when it finishes (HV_NOWAIT=1 skips the wait)"; exit 0
    fi
    docker rm harvest-job >/dev/null 2>&1
    docker run -d --name harvest-job --user 1000:100 -e HOME=/tmp --cpus "${HV_CPUS:-8}" --memory "${HV_MEM:-16g}" --memory-swap "${HV_MEM:-16g}" -e HARVEST_OUT=/out -e BOOKS_ROOT=/extras \
      -v "/portainer/Files/AppData/Config/hal9000-ops/tools/harvest":/app:ro -v "$R/extras":/extras:ro -v "$R/extras/harvest":/out \
      --entrypoint bash harvest-ocr -c 'python /app/harvest_job.py "$@" > /out/_job.log 2>&1' job "$T" "$@" >/dev/null \
      && echo "STARTED harvest of extras/$T (text books first, OCR books last)"
    if docker ps --format '{{.Names}}' | grep -qx harvest-job; then
      case " $* " in *" nodocling "*) ;; *) nohup setsid python3 /portainer/Files/AppData/Config/hal9000-ops/tools/harvest/hv_after.py "$T" "$@" >> "$R/extras/harvest/_job.after.log" 2>&1 < /dev/null & ;; esac
    fi
    ;;
  stop)
    pkill -f hv_after.py; docker rm -f harvest-docling harvest-tables harvest-index >/dev/null 2>&1
    docker rm -f harvest-job >/dev/null 2>&1 && echo "STOPPED" || echo "no harvest job to stop"
    ;;
  *) echo "usage: hv.sh start <target> [redo] [noindex] [monsters] | stop"; exit 2;;
esac
