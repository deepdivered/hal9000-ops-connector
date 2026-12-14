#!/bin/bash
[ "$(id -u)" = 0 ] || exec sudo "$0" "$@"
# Exit 0 (busy) if a video/sound edit is running on hal9000: stems/bakeoff containers, or ffmpeg/demucs/whisper inside video-editor. Used by the OCR launchers to wait their turn.
docker ps --format '{{.Names}}' | grep -q -E 'stems|^bakeoff-' && exit 0
docker top video-editor -eo args 2>/dev/null | tail -n +2 | grep -q -E 'ffmpeg|demucs|whisper|separate|stems|render' && exit 0
exit 1
