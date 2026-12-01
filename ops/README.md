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
- That the image `tecnativa/docker-socket-proxy:0.3.0` and `tailscale/tailscale:v1.80.2` tags exist (pinned versions from memory; adjust if not).

## Test without Docker
```
pip install -r requirements.txt
python stub_docker.py &
SECRET_PATH=<32+ random chars> DOCKER_API=http://127.0.0.1:2375 python server.py
```

## Not yet here
Proper sign-in (OAuth). The connector URL is a long secret path, as in the hello test. Sign-in comes before any tool that changes things.
