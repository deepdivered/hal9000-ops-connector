# hal9000-hello: Step 1 test connector

A throwaway MCP connector with two tools, `hello` and `echo`. It has no Docker,
SSH, file or network access. It exists only to answer one question: can a
claude.ai custom connector be called from a project thread?

Tested in the cloud on 2026-12-01 with the official MCP Python SDK (mcp 2.3.0):
initialize, tools/list and tools/call all work; a wrong path returns 404 and a
foreign Host header returns 421.

## Run it (any computer, not hal9000)

claude.ai calls connectors from Anthropic's cloud, so the URL must be public
HTTPS. Pick one:

**A. Docker + Tailscale Funnel** (matches the final design)

    docker build -t hal9000-hello .
    SECRET=$(openssl rand -hex 16); echo $SECRET
    docker run --rm -p 8000:8000 \
      -e PUBLIC_HOST=<machine>.<tailnet>.ts.net -e SECRET_PATH=$SECRET hal9000-hello
    # in another terminal:
    tailscale funnel 8000

**B. Python + Cloudflare quick tunnel** (no account needed)

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cloudflared tunnel --url http://localhost:8000      # prints https://<random>.trycloudflare.com
    PUBLIC_HOST=<random>.trycloudflare.com SECRET_PATH=$(openssl rand -hex 16) .venv/bin/python server.py

The server prints the connector URL on start:
`https://PUBLIC_HOST/SECRET_PATH/mcp`

## Add it in claude.ai

Settings → Connectors → Add custom connector. Name `hal9000-hello`, paste the
URL, leave OAuth fields empty. The secret path is the only lock, which is fine
for a test that can only say hello. Remove the connector and stop the server
when the test is done.

## The test

Start a new thread in the project and ask it to call `hello`. If the tool shows
up and answers, custom connectors work from project threads and Step 2 can
start. If not, the plan changes before anything goes on hal9000.
