# Step 2: read-only ops connector

Looks at Docker on hal9000. It cannot start, stop, create or change anything.

## Tools
`list_containers`, `inspect_container` (secret-looking env values hidden), `container_logs` (max 500 lines, marked untrusted), `container_stats`, `disk_usage`, `list_images`, `list_volumes`, `list_networks`.

## How it is built
- **docker-proxy** reads Docker's socket but only allows GET (no `POST`, no exec, no secrets). It sits on an internal network with no internet.
- **ops-connector** (this code) talks only to the proxy. It has no socket, no mounts and no capabilities.
- **tailscale** gives the connector a public Funnel address. It runs in userspace mode, so it needs no extra privileges.

## To check on the server before relying on it
- The proxy image's own rules for `GET /containers/<id>/archive` (file download from a container). Our code never calls it, but the proxy should refuse it; test with `curl` from inside the `back` network.
- That the image `tecnativa/docker-socket-proxy:v0.5.0` and `tailscale/tailscale:v1.104.7` tags exist (pinned versions from memory; adjust if not).

## Test without Docker
```
pip install -r requirements.txt
python stub_docker.py &
SECRET_PATH=<32+ random chars> DOCKER_API=http://127.0.0.1:2375 python server.py
```

## Not yet here
Proper sign-in (OAuth). The connector URL is a long secret path, as in the hello test. Sign-in comes before any tool that changes things.

# Step 3: shell commands with phone approval

`compose.approval.yml` (replaces the Step 2 stack), `approver/` (approval service), `runner/claude-ops-run` (host side), `shell.py` (connector side), `HOST_SETUP.md` (host steps, none done yet).

New tools: `run_command(command, reason, undo)` and `command_status(id)`.
- Look-only commands (a short list like `ls`, `df`, `docker ps`, no pipes or redirects, no sudo) run at once.
- Everything else waits for Ed's tap on the approval page (tailnet only, PIN, CSRF token). The page shows the exact command, the reason, the undo and warnings (sudo, protected containers `caddy`, `ubooquity-companion`, `Ubooquity`, odd characters, no undo, looks destructive).
- The approver signs `id + expiry + exact command text`. The host runner checks that signature, the expiry, the kill-switch file, and that the id was never used, then runs the text as `claude-ops`. A changed character fails the check.
- The connector holds the SSH key but not the signing secret, so a hacked connector can ask but cannot approve.
- Kill switches: button on the approval page, `touch /etc/claude-ops/DISABLED` on the host, or stop the containers.

Tested locally: `python test_approval.py` (approval service and runner, 30 checks). Not tested: the SSH hop, the compose file on real Docker, Tailscale serve for the approval page.
Known limits: the audit log lives in two places (approver volume and `/var/log/claude-ops/audit.jsonl` on the host); someone who gets root on the host can edit either. Output of commands is returned to Claude as untrusted text.

Phone notifications: the approval page can show a silent "a command is waiting" notification (web push). The message never contains the command. The approver therefore has an `egress` network so it can reach the push services (Google, Apple, Mozilla, Microsoft only are accepted as subscription hosts). Turn it on once from the page with the "Turn on notifications" button.
