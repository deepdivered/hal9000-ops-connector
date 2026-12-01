#!/usr/bin/env bash
# Writes the hal9000 ops stack (compose file + secrets file) on the server. Does NOT start anything.
# Run as your normal user (it uses sudo). Secrets are read from the server itself or typed at hidden
# prompts, so nothing secret has to pass through chat or the clipboard.
set -euo pipefail
SUDO="${SUDO-sudo}"
DIR="${DIR:-/portainer/Files/AppData/Config/hal9000-ops}"
KEY="${KEY:-/tmp/claude-ops-key}"
SECRETFILE="${SECRETFILE:-/etc/claude-ops/secret}"
HOSTPUB="${HOSTPUB:-/etc/ssh/ssh_host_ed25519_key.pub}"
TSDOMAIN="${TSDOMAIN:-hal9000-ops.tailf9328.ts.net}"

[ -f "$KEY" ] || { echo "Missing $KEY (the private key from Step 9). Stop."; exit 1; }
[ -e "$DIR/.env" ] && { echo "$DIR/.env already exists. Stop, nothing changed."; exit 1; }

ask() { local v; read -r -s -p "$1: " v; echo >&2; printf '%s' "$v"; }
TS1="$(ask 'Paste Tailscale key 1 (TS_AUTHKEY, hidden)')"
TS2="$(ask 'Paste Tailscale key 2 (TS_AUTHKEY_APPROVE, hidden)')"
P1="$(ask 'Choose a PIN, 6+ digits (hidden)')"
P2="$(ask 'Type the PIN again (hidden)')"
[ "$P1" = "$P2" ] || { echo "PINs differ. Stop, nothing changed."; exit 1; }
[ "${#P1}" -ge 6 ] || { echo "PIN too short. Stop, nothing changed."; exit 1; }
case "$TS1$TS2" in *tskey-auth-*tskey-auth-*) ;; *) echo "Those don't look like Tailscale keys. Stop, nothing changed."; exit 1;; esac

$SUDO mkdir -p "$DIR"
$SUDO tee "$DIR/compose.yml" > /dev/null <<'EOF_COMPOSE'
services:
  docker-proxy:
    image: tecnativa/docker-socket-proxy:v0.5.0
    restart: unless-stopped
    environment:
      CONTAINERS: "1"
      IMAGES: "1"
      NETWORKS: "1"
      VOLUMES: "1"
      INFO: "1"
      SYSTEM: "1"
      POST: "0"
      EXEC: "0"
      SECRETS: "0"
      CONFIGS: "0"
      SERVICES: "0"
      TASKS: "0"
      SWARM: "0"
      BUILD: "0"
      COMMIT: "0"
      PLUGINS: "0"
      AUTH: "0"
      DISTRIBUTION: "0"
      SESSION: "0"
      NODES: "0"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
    networks: [back]
    security_opt: ["no-new-privileges:true"]

  ops-connector:
    image: ghcr.io/deepdivered/hal9000-ops-connector:latest
    restart: unless-stopped
    environment:
      PUBLIC_HOST: ${TS_DOMAIN}
      SECRET_PATH: ${SECRET_PATH}
      DOCKER_API: http://docker-proxy:2375
      APPROVER_URL: http://approver:8080
      INTERNAL_TOKEN: ${INTERNAL_TOKEN}
      SSH_HOST: host.docker.internal
      SSH_PORT: ${SSH_PORT:-22}
      SSH_PRIVATE_KEY_B64: ${SSH_PRIVATE_KEY_B64}
      SSH_KNOWN_HOSTS: ${SSH_KNOWN_HOSTS}
    extra_hosts: ["host.docker.internal:host-gateway"]
    depends_on: [docker-proxy, approver]
    networks: [front, back, approve]
    read_only: true
    tmpfs: [/tmp]
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]

  approver:
    image: ghcr.io/deepdivered/hal9000-ops-approver:latest
    restart: unless-stopped
    environment:
      SIGNING_SECRET: ${SIGNING_SECRET}
      INTERNAL_TOKEN: ${INTERNAL_TOKEN}
      APPROVE_PIN: ${APPROVE_PIN}
      PROTECTED: caddy,ubooquity-companion,Ubooquity
    volumes:
      - approver-data:/data
    networks: [approve, ui]
    read_only: true
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]

  tailscale:
    image: tailscale/tailscale:v1.104.7
    restart: unless-stopped
    hostname: hal9000-ops
    environment:
      TS_AUTHKEY: ${TS_AUTHKEY}
      TS_HOSTNAME: hal9000-ops
      TS_STATE_DIR: /var/lib/tailscale
      TS_USERSPACE: "true"
      TS_SERVE_CONFIG: /tmp/serve.json
      SERVE_JSON: '{"TCP":{"443":{"HTTPS":true}},"Web":{"$${TS_CERT_DOMAIN}:443":{"Handlers":{"/":{"Proxy":"http://ops-connector:8000"}}}},"AllowFunnel":{"$${TS_CERT_DOMAIN}:443":true}}'
    entrypoint: ["/bin/sh", "-c", "printf '%s' \"$$SERVE_JSON\" > /tmp/serve.json && exec /usr/local/bin/containerboot"]
    volumes:
      - tailscale-state:/var/lib/tailscale
    depends_on: [ops-connector]
    networks: [front]
    security_opt: ["no-new-privileges:true"]

  # No Funnel here: the phone page is on your tailnet only.
  tailscale-approve:
    image: tailscale/tailscale:v1.104.7
    restart: unless-stopped
    hostname: hal9000-approve
    environment:
      TS_AUTHKEY: ${TS_AUTHKEY_APPROVE}
      TS_HOSTNAME: hal9000-approve
      TS_STATE_DIR: /var/lib/tailscale
      TS_USERSPACE: "true"
      TS_SERVE_CONFIG: /tmp/serve.json
      SERVE_JSON: '{"TCP":{"443":{"HTTPS":true}},"Web":{"$${TS_CERT_DOMAIN}:443":{"Handlers":{"/":{"Proxy":"http://approver:8081"}}}}}'
    entrypoint: ["/bin/sh", "-c", "printf '%s' \"$$SERVE_JSON\" > /tmp/serve.json && exec /usr/local/bin/containerboot"]
    volumes:
      - tailscale-approve-state:/var/lib/tailscale
    depends_on: [approver]
    networks: [front, ui]
    security_opt: ["no-new-privileges:true"]

volumes:
  tailscale-state:
  tailscale-approve-state:
  approver-data:

networks:
  front: {}
  back:
    internal: true    # the Docker proxy has no route to the internet
  approve:
    internal: true    # connector <-> approver only
  ui:
    internal: true    # approver <-> its tailscale container only
EOF_COMPOSE
ENVTMP="$(mktemp)"; trap 'rm -f "$ENVTMP"' EXIT; chmod 600 "$ENVTMP"
{
  echo "TS_DOMAIN=$TSDOMAIN"
  echo "TS_AUTHKEY=$TS1"
  echo "TS_AUTHKEY_APPROVE=$TS2"
  echo "APPROVE_PIN=$P1"
  echo "SIGNING_SECRET=$($SUDO cat "$SECRETFILE")"
  echo "INTERNAL_TOKEN=$(openssl rand -hex 24)"
  echo "SECRET_PATH=$(openssl rand -hex 24)"
  echo "SSH_PORT=${SSH_PORT:-222}"
  echo "SSH_PRIVATE_KEY_B64=$(base64 -w0 "$KEY")"
  echo "SSH_KNOWN_HOSTS=\"host.docker.internal $(cut -d' ' -f1,2 "$HOSTPUB")\""
} > "$ENVTMP"
$SUDO install -m 0600 -o root -g root "$ENVTMP" "$DIR/.env"
echo "Wrote $DIR/compose.yml and $DIR/.env (secrets, root only). Nothing started."
if command -v docker >/dev/null; then (cd "$DIR" && $SUDO docker compose config -q && echo "Compose file checks out.") ; fi
