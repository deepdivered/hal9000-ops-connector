---
name: "hal9000-job-runner"
description: "Use before running any long or heavy job on Ed's hal9000 server (renders, scans, Whisper, sound separation, subtitle sync) and when the server or connector fails."
---

# Running jobs safely on hal9000

First read claude/project-rules.md. Tool details: claude/tools-cheatsheet.md.

## Core rules
- ONE heavy job at a time. Heavy = ffmpeg renders, Whisper/transcribing, picture scans, scene detection, picture matching, PureFrame, sound separation (CDX23/stems), ffsubsync/alass, and OCR/table harvests (hv.sh, harvest_start, tables4, docling, bake-offs, any rerun such as grid-rerun). Two at once once made the server unresponsive (no ssh, no dashboard).
- Before starting one: check what is already running (`sudo docker ps`, `sudo docker exec video-editor ps aux`, `uptime`). Also check for OCR work: `sudo docker ps --format '{{.Names}}' | grep -E 'harvest-|grid-|bakeoff-|stems'`. The OCR launcher (tools/harvest/hv.sh) queues itself behind a running video/sound edit, but video/sound jobs must wait for OCR themselves. If something heavy is running, wait for it to finish. Light work (reading files, ls, small ffprobe, web lookups) is fine alongside.
- Every heavy `docker run` (stems, OCR reruns, bake-offs) must carry `--memory 16g --memory-swap 16g` and `--cpus`. Only one heavy job runs at a time, so it gets that much RAM; do not go higher, because the always-on stack uses about 15-18 GB of the 31.8 GB. An uncapped OCR rerun (grid-rerun, Dec 13) grew to about 9 GB and froze the host. Prefer the capped launchers in tools/harvest over hand-written docker run. Before sending any multi-line command, check it first with bash -n and shellcheck in the Claude workspace (on the server: tools/check.sh FILE).
- Run heavy jobs with `nice -n 19`, in pieces where possible (short stretches, not whole movies at once; sound separation is very slow, about 2x realtime).
- Never touch Jellyfin or the library; use scratch folders. Keep originals and old outputs until Ed approves; give new versions new file names.
- Confirm with Ed before deleting anything (give the exact file name and what it is, even if he says delete it).
- No undo or rollback commands in chat for the hal9000 connector (the approval app has an Undo button). Links clickable.

## How to run
- Commands go through hal9000_ops run_command (user claude-ops, sudo explicit, `sudo docker ...` only, full paths, `cd` inside the same command). Look-only commands run at once; others wait for Ed's Approve tap, then command_status. Keep commands under about 10,000 characters; for bigger scripts write to /tmp in pieces, run, then ask Ed before deleting the script (a throwaway made seconds ago in the same step may be removed, say so).
- ffmpeg/ffprobe exist only inside the container: `sudo docker exec video-editor ...`. `chmod 777` host work folders before the container writes.
- Connector call limit is about 230-300 s. Never sleep 240 s or more. Run long jobs in the background (`docker exec -d`, nohup) with a log or status file, and poll with short commands (waits of about 120 s or less).
- Set a send_later check-in instead of waiting for Ed to say "continue". Say in the check-in message what to look at and what to do next.
- Do not run frame checks while a render is going.
- Update claude/handoff.md BEFORE starting a heavy job (what is running, expected time, output file name) and when it ends or fails.

## When the server or connector fails
- If hal9000_ops fails to connect or the server is unresponsive, say so ONCE in plain words, do not keep retrying, and do not claim any file was changed or deleted. Try the reconnect once (a tool search with the server name); if it still fails, stop.
- Tell Ed the safe next steps: wait a few minutes (a heavy job may be finishing), then check the dashboard; if it stays frozen, power-cycle at the machine or smart plug. Saved files and project notes survive a reboot; a render in progress would need to be started again.
- If Ed asks for a command to stop a job, give one that targets only that job's processes inside the container (`sudo docker exec video-editor sh -c "pkill -f '<script names>'; sleep 2; ps aux | grep -E '<script names>' | grep -v grep || echo stopped"`), and ask which processes if you do not know the names.
- After the server is back: check what was running, report what was lost, and record it in claude/handoff.md.