#!/usr/bin/env bash
# Updates an installed ops stack to the newest version of this repo. Your .env (names, keys, PIN), saved logins, browser
# profile and Tailscale machines are kept.   sudo ops/host/update.sh [--check] [--foreground] [--library /full/path] [--settled]
#   --check       only say whether something new is available
#   --library P   let Claude read the books and documents in folder P (written to .env as READER_LIBRARY)
#   --settled     use compose.yml exactly as it is now, after you settled a clash between your changes and an update
#   --foreground  run here instead of in the background (the default is the background, because the update restarts the connector
#                 it may have been started from)
# What it does: get the new code, merge the new compose file with changes you made to yours, build, start, check. If the build
# fails nothing has changed; if the new version does not start properly, the old one is put back.
set -uo pipefail
DIR="${DIR:-/portainer/Files/AppData/Config/hal9000-ops}"
LOG="$DIR/tmp/ops-update.log"
VERSION_FILE="$DIR/.deployed-version"

stop() { echo "STOPPED: $*"; exit 1; }
# one plain value from .env, without running the file
env_value() { sed -n "s/^$1=//p" "$DIR/.env" | tail -1 | sed -E 's/^"([^"]*)".*$/\1/; t; s/[[:space:]]+#.*$//; s/[[:space:]]+$//'; }
dc() { (cd "$DIR" && docker compose "$@"); }
as_owner() { if [ "$OWNER" = root ]; then "$@"; else runuser -u "$OWNER" -- "$@"; fi; }
repo() { as_owner git -C "$REPO_DIR" "$@"; }
container() { dc ps -q "$1" 2>/dev/null | head -1; }

healthy() {
  local bad="" _
  for _ in $(seq 12); do
    sleep 5
    bad="$(comm -23 <(dc config --services | sort) <(dc ps --status running --services | sort) | xargs)"
    [ -z "$bad" ] || continue
    bad="the connector does not answer"
    dc exec -T ops-connector python - <<'PY' >/dev/null 2>&1 || continue
import os, urllib.error, urllib.request as u
try:
    u.urlopen("http://127.0.0.1:8000/", timeout=4)
except urllib.error.HTTPError:
    pass
if os.environ.get("READER_URL"):
    u.urlopen(os.environ["READER_URL"].rstrip("/") + "/health", timeout=4)
if os.environ.get("HEADLESS_CDP"):
    import socket
    from urllib.parse import urlsplit
    h = urlsplit(os.environ["HEADLESS_CDP"])   # Chrome only answers to an IP address
    u.urlopen(f"http://{socket.gethostbyname(h.hostname)}:{h.port}/json/version", timeout=4)
PY
    # still up a little later, so not in a crash loop
    [ -n "${SETTLED:-}" ] && return 0
    SETTLED=1
  done
  echo "Not working after a minute: $bad"
  return 1
}

put_back() {
  echo "Putting the old version back..."
  local s img
  for s in $(comm -13 <(cd "$DIR" && docker compose -f "$BACKUP/compose.yml" --project-directory "$DIR" config --services | sort) <(dc config --services | sort)); do
    dc rm -sf "$s" >/dev/null 2>&1
  done
  cp "$BACKUP/compose.yml" "$DIR/compose.yml"
  for img in $LOCAL_IMAGES; do docker tag "${img%:*}:previous" "$img" 2>/dev/null; done
  [ -n "$OLD" ] && repo reset -q --keep "$OLD"
  dc up -d --no-build && dc up -d --no-build --force-recreate chromium chromium-cdp
  SETTLED=""
  if healthy; then stop "the update did not work, and the old version is running again. See the lines above for the reason."
  else stop "the update did not work and the old version is not fully up either. Backup: $BACKUP"; fi
}

main() {
  local check="" library="" args=("$@") foreground="" settled=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --check) check=1;; --foreground) foreground=1;; --settled) settled=1;;
      --library) library="${2:-}"; library="${library%/}"; shift
        case "$library" in /*) ;; *) stop "--library needs a full path starting with / (and not / itself)";; esac
        case "$library" in *[:\"\$\\]*) stop "that folder name has a character Docker cannot take";; esac
        [ -d "$library" ] || stop "no such folder: $library";;
      *) stop "unknown option $1";;
    esac
    shift
  done
  [ "$(id -u)" = 0 ] || stop "run it with sudo"
  { [ -f "$DIR/compose.yml" ] && [ -f "$DIR/.env" ]; } || stop "no install found in $DIR"
  REPO_DIR="$(env_value REPO_DIR)"
  { [ -n "$REPO_DIR" ] && [ -n "$(env_value SERVER_NAME)" ]; } || stop "this is an install from before December 14 2026. See 'If an earlier install used the old files' in INSTALL_WITH_CLAUDE.md"
  [ -d "$REPO_DIR/.git" ] || stop "$REPO_DIR is not a git copy of the repo"
  OWNER="$(stat -c %U "$REPO_DIR/.git")"

  if [ -z "$check$foreground" ] && command -v systemd-run >/dev/null; then
    mkdir -p "$DIR/tmp"; : > "$LOG"
    systemd-run --quiet --collect --unit=ops-update --setenv=DIR="$DIR" -p StandardOutput="append:$LOG" -p StandardError="append:$LOG" \
      bash "$(readlink -f "$0")" --foreground ${args[@]+"${args[@]}"} || stop "could not start (is an update already running?)"
    echo "The update is running in the background and takes about 5 to 15 minutes. The connector drops out for a moment near the end."
    echo "Progress: $LOG   (it ends with DONE or STOPPED)"
    exit 0
  fi
  exec 9>/run/ops-update.lock; flock -n 9 || stop "an update is already running"

  repo fetch -q origin main || stop "could not reach GitHub"
  local deployed new
  deployed="$(cat "$VERSION_FILE" 2>/dev/null)"; new="$(repo rev-parse origin/main)"
  if [ "$deployed" = "$new" ] && [ -z "$library" ]; then echo "DONE: already on the newest version."; exit 0; fi
  if [ -n "$check" ]; then
    echo "Something new is available:"; repo log --format='- %s (%ad)' --date=short ${deployed:+"$deployed.."}origin/main | head -15; exit 0
  fi
  if [ -n "$(repo status --porcelain --untracked-files=no)" ]; then
    repo status --short --untracked-files=no
    stop "these files in $REPO_DIR were changed on this server. Save or undo those changes first, so they are not lost."
  fi

  OLD="${OPS_UPDATE_OLD:-$(repo rev-parse HEAD)}"
  if [ "$(repo rev-parse HEAD)" != "$new" ]; then
    repo merge -q --ff-only origin/main || stop "$REPO_DIR has commits of its own, so the new version cannot simply be added"
    exec 9>&-   # go on with the new version of this script
    OPS_UPDATE_OLD="$OLD" exec bash "$REPO_DIR/ops/host/update.sh" --foreground ${library:+--library "$library"} ${settled:+--settled}
  fi
  # code pulled by hand before this ran: the version in use is the recorded one, else the one before that pull
  [ -n "${OPS_UPDATE_OLD:-}" ] || OLD="${deployed:-$(repo rev-parse -q --verify 'HEAD@{1}')}"
  echo "Updating to: $(repo log -1 --format='%s (%ad)' --date=short)"

  BACKUP="$DIR/backups/ops-update-$(date +%Y%m%d-%H%M%S)"
  install -d -m 0700 "$BACKUP" && cp "$DIR/compose.yml" "$BACKUP/compose.yml" || stop "could not make a backup"

  # Merge: find the published compose file yours came from, then add the changes since then to yours.
  # The version is recorded after each update; before the first one, take the closest (the older one when two are as close).
  local sha n best="" least="" tpl="ops/compose.example.yml" from
  if [ -n "$settled" ]; then from="$new"; elif [ -n "$deployed" ]; then from="$deployed"; else from="$(repo log --format=%H -- "$tpl")"; fi
  for sha in $from; do
    repo show "$sha:$tpl" > "$BACKUP/candidate.yml" 2>/dev/null || continue
    n="$(git diff --no-index --numstat "$BACKUP/candidate.yml" "$DIR/compose.yml" | awk '{print $1 + $2}')"; n="${n:-0}"
    if [ -z "$least" ] || [ "$n" -le "$least" ]; then least="$n"; best="$sha"; cp "$BACKUP/candidate.yml" "$BACKUP/base.yml"; fi
  done
  rm -f "$BACKUP/candidate.yml"
  [ -n "$best" ] || stop "could not find the published version of compose.yml"
  local next="$DIR/compose.next.yml"
  trap 'rm -f "$DIR/compose.next.yml"' EXIT
  if ! git merge-file -p "$DIR/compose.yml" "$BACKUP/base.yml" "$REPO_DIR/$tpl" > "$next"; then
    cp "$next" "$BACKUP/compose.conflict.yml"
    stop "your own changes to compose.yml touch the same lines as the update. Nothing was changed. Settle the <<<<<<< parts of $BACKUP/compose.conflict.yml, save it as $DIR/compose.yml, and run this again with --settled."
  fi
  [ "$least" = 0 ] || echo "Kept your own changes to compose.yml ($least lines)."

  if [ -n "$library" ]; then
    cp -p "$DIR/.env" "$BACKUP/env"; chmod 600 "$BACKUP/env"
    sed -i '/^READER_LIBRARY=/d' "$DIR/.env"
    [ -z "$(tail -c1 "$DIR/.env")" ] || echo >> "$DIR/.env"
    printf 'READER_LIBRARY="%s"\n' "$library" >> "$DIR/.env"
  fi
  mkdir -p "$DIR/library" "$DIR/tmp" "$DIR/keep"

  dc -f compose.next.yml config -q || stop "the new compose file does not check out. Nothing was changed."
  LOCAL_IMAGES="$(dc config --images | grep -E ':(local|chrome)$' | sort -u)"
  local img
  for img in $LOCAL_IMAGES; do docker tag "$img" "${img%:*}:previous" 2>/dev/null; done
  echo "Building (the first time takes several minutes)..."
  if ! dc -f compose.next.yml build --quiet; then
    for img in $LOCAL_IMAGES; do docker tag "${img%:*}:previous" "$img" 2>/dev/null; done
    [ -n "$OLD" ] && repo reset -q --keep "$OLD"
    stop "the build failed. The running version was not touched."
  fi

  # download new parts now, so a slow or failed download does not touch what is running
  for want in $(dc -f compose.next.yml config --images | sort -u); do
    docker image inspect "$want" >/dev/null 2>&1 && continue
    echo "Downloading $want ..."
    docker pull -q "$want" >/dev/null && continue
    for img in $LOCAL_IMAGES; do docker tag "${img%:*}:previous" "$img" 2>/dev/null; done
    [ -n "$OLD" ] && repo reset -q --keep "$OLD"
    stop "a download failed. The running version was not touched."
  done

  local added; added="$(comm -13 <(dc config --services | sort) <(dc -f compose.next.yml config --services | sort) | xargs)"
  [ -z "$added" ] || echo "New parts: $added"
  echo "Starting the new version..."
  local chromium_before; chromium_before="$(container chromium)"
  cat "$next" > "$DIR/compose.yml"
  dc up -d --no-build || put_back
  # the browser's scripts come straight from the repo, so it needs a restart to use new ones; its helper shares its network
  if [ "$chromium_before" != "$(container chromium)" ] || [ -z "$OLD" ] || [ -n "$(repo diff --name-only "$OLD" HEAD -- chromium)" ]; then
    dc up -d --no-build --force-recreate chromium chromium-cdp || put_back
  fi
  if [ -n "$OLD" ] && [ -n "$(container headless)" ] && [ -n "$(repo diff --name-only "$OLD" HEAD -- headless)" ]; then
    dc up -d --no-build --force-recreate headless || put_back
  fi
  SETTLED=""
  healthy || put_back
  echo "$new" > "$VERSION_FILE"
  if [ -f /usr/local/sbin/claude-ops-run ] && ! cmp -s /usr/local/sbin/claude-ops-run "$REPO_DIR/ops/runner/claude-ops-run"; then
    echo "NOTE: the command runner in /usr/local/sbin differs from the repo's ops/runner/claude-ops-run. Compare them; this script does not replace it."
  fi
  echo "DONE: updated and working. Backup of the old compose file: $BACKUP"
  echo "Start a new Claude chat to see new tools."
}
main "$@"
