#!/usr/bin/env bash
# Writes the ops stack (compose file + secrets file) on YOUR server. Does NOT start anything.
# Run as your normal user (it uses sudo) from the repo's ops/host folder, after HOST_SETUP.md steps 0-5 (claude-ops user,
# runner, secret file, forced-command SSH key at $KEY). Secrets are read from the server itself or typed at hidden
# prompts, so nothing secret passes through chat, the clipboard, or git.
set -euo pipefail
SUDO="${SUDO-sudo}"
DIR="${DIR:-/portainer/Files/AppData/Config/hal9000-ops}"   # plain folder name used by the tools; keep it
KEY="${KEY:-/tmp/claude-ops-key}"
SECRETFILE="${SECRETFILE:-/etc/claude-ops/secret}"
HOSTPUB="${HOSTPUB:-/etc/ssh/ssh_host_ed25519_key.pub}"
REPO_DIR="${REPO_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"

[ -f "$KEY" ] || { echo "Missing $KEY (the private SSH key from HOST_SETUP.md). Stop."; exit 1; }
[ -e "$DIR/.env" ] && { echo "$DIR/.env already exists. Stop, nothing changed."; exit 1; }

say() { local v; read -r -p "$1: " v; printf '%s' "$v"; }
ask() { local v; read -r -s -p "$1: " v; echo >&2; printf '%s' "$v"; }

SERVER_NAME="$(say 'Name for YOUR server (lowercase letters, digits, dashes; e.g. barn)')"
case "$SERVER_NAME" in ""|*[!a-z0-9-]*|-*) echo "Use only a-z, 0-9 and dashes. Stop, nothing changed."; exit 1;; esac
OWNER_NAME="$(say 'Your first name (how Claude addresses you)')"
TSDOMAIN="$(say "Full Tailscale name of the -ops machine, e.g. ${SERVER_NAME}-ops.tailXXXX.ts.net (find your tailnet name in the Tailscale admin console under DNS; leave empty to fill in later)")"
BLOCK="$(say 'Address(es) the browser must NOT reach, comma separated (e.g. your router, 192.168.1.1)')"
[ -n "$BLOCK" ] || { echo "BROWSER_BLOCK is required. Stop, nothing changed."; exit 1; }
LIBRARY="$(say "Folder of books and documents Claude may read, full path (not one that holds passwords or keys; leave empty for a new $DIR/library)")"
if [ -n "$LIBRARY" ]; then
  LIBRARY="${LIBRARY%/}"
  case "$LIBRARY" in /*) ;; *) echo "Give a full path starting with / (and not / itself). Stop, nothing changed."; exit 1;; esac
  case "$LIBRARY" in *[:\"\$\\]*) echo "That folder name has a character Docker cannot take. Stop, nothing changed."; exit 1;; esac
  $SUDO test -d "$LIBRARY" || { echo "No such folder: $LIBRARY. Stop, nothing changed."; exit 1; }
fi
TS1="$(ask "Paste Tailscale key 1 for ${SERVER_NAME}-ops (hidden)")"
TS2="$(ask "Paste Tailscale key 2 for ${SERVER_NAME}-approve (hidden)")"
P1="$(ask 'Choose a PIN for the approval page, 6+ digits (hidden)')"
P2="$(ask 'Type the PIN again (hidden)')"
[ "$P1" = "$P2" ] || { echo "PINs differ. Stop, nothing changed."; exit 1; }
[ "${#P1}" -ge 6 ] || { echo "PIN too short. Stop, nothing changed."; exit 1; }
case "$TS1$TS2" in *tskey-auth-*tskey-auth-*) ;; *) echo "Those don't look like Tailscale auth keys. Stop, nothing changed."; exit 1;; esac

$SUDO mkdir -p "$DIR" "$DIR"/{tmp,tools,backups,keep,browser-files/.incoming,pool-downloads,library} \
  /portainer/Files/AppData/Config/chromium/{config,policies,screen-agent}
$SUDO cp "$REPO_DIR/ops/compose.example.yml" "$DIR/compose.yml"
$SUDO chown -R 10001:1000 /portainer/Files/AppData/Config/chromium/config "$DIR/browser-files/.incoming" "$DIR/pool-downloads" 2>/dev/null || true
ENVTMP="$(mktemp)"; trap 'rm -f "$ENVTMP"' EXIT; chmod 600 "$ENVTMP"
{
  echo "SERVER_NAME=$SERVER_NAME"
  echo "OWNER_NAME=\"$OWNER_NAME\""
  echo "REPO_DIR=$REPO_DIR"
  echo "TZ=${TZ:-UTC}"
  echo "TS_DOMAIN=$TSDOMAIN"
  echo "TS_AUTHKEY=$TS1"
  echo "TS_AUTHKEY_APPROVE=$TS2"
  echo "APPROVE_PIN=$P1"
  echo "SIGNING_SECRET=$($SUDO cat "$SECRETFILE")"
  echo "INTERNAL_TOKEN=$(openssl rand -hex 24)"
  echo "SECRET_PATH=$(openssl rand -hex 24)"
  echo "SSH_PORT=${SSH_PORT:-22}"
  echo "SSH_PRIVATE_KEY_B64=$(base64 -w0 "$KEY")"
  echo "SSH_KNOWN_HOSTS=\"host.docker.internal $(cut -d' ' -f1,2 "$HOSTPUB")\""
  echo "BROWSER_BLOCK=$BLOCK"
  echo "POOL_HOST_DIR=$DIR/pool-downloads"
  echo "READER_LIBRARY=\"${LIBRARY:-$DIR/library}\""
  echo "READER_UID=${READER_UID:-1000}"
  echo "READER_GID=${READER_GID:-100}"
} > "$ENVTMP"
$SUDO install -m 0600 -o root -g root "$ENVTMP" "$DIR/.env"
echo "Wrote $DIR/compose.yml and $DIR/.env (secrets, root only). Nothing started."
echo "Next: build the images and the browser extension, create the VNC password, then 'docker compose up -d' (INSTALL_WITH_CLAUDE.md, steps 6-9)."
if command -v docker >/dev/null; then (cd "$DIR" && $SUDO docker compose config -q && echo "Compose file checks out.") ; fi
