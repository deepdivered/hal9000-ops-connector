"""Throwaway "hello" MCP connector for Step 1 of the hal9000 Ops Connector.

It has no access to Docker, SSH, files or the network. Its only job is to show
whether a claude.ai custom connector can be called from project threads.

Settings (environment variables):
  PUBLIC_HOST   the public hostname, e.g. mybox.tailnet-name.ts.net  (required when exposed)
  SECRET_PATH   a long random string; the connector URL is https://PUBLIC_HOST/SECRET_PATH/mcp
  PORT          listen port, default 8000
"""
import datetime
import os
import secrets
import socket

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "").strip()
SECRET_PATH = os.environ.get("SECRET_PATH", "").strip().strip("/") or secrets.token_urlsafe(24)
PORT = int(os.environ.get("PORT", "8000"))

server = MCPServer(
    name="hal9000-hello",
    instructions="Test connector. It only says hello. It cannot touch any server.",
    version="0.1.0",
)


@server.tool()
def hello(name: str = "Ed") -> str:
    """Say hello. Harmless test tool for checking that the connector is reachable."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    return f"Hello {name}, from the hal9000-hello test connector. Server time is {now}."


@server.tool()
def echo(text: str) -> str:
    """Return the text unchanged, capped at 500 characters."""
    return text[:500]


allowed_hosts = ["127.0.0.1:*", "localhost:*"]
allowed_origins = ["http://127.0.0.1:*", "http://localhost:*", "https://claude.ai"]
if PUBLIC_HOST:
    allowed_hosts += [PUBLIC_HOST, f"{PUBLIC_HOST}:*"]
    allowed_origins += [f"https://{PUBLIC_HOST}"]

app = server.streamable_http_app(
    streamable_http_path=f"/{SECRET_PATH}/mcp",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    ),
)

if __name__ == "__main__":
    shown_host = PUBLIC_HOST or f"localhost:{PORT}"
    scheme = "https" if PUBLIC_HOST else "http"
    print(f"Connector URL: {scheme}://{shown_host}/{SECRET_PATH}/mcp  (on {socket.gethostname()})", flush=True)
    uvicorn.run(app, host=os.environ.get("BIND", "0.0.0.0"), port=PORT, log_level="info")
