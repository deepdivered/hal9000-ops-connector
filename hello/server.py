"""Throwaway "hello" MCP connector for Step 1 of the hal9000 Ops Connector.

It has no access to Docker, SSH, files or the network. Its only job is to show
whether a claude.ai custom connector can be called from project threads.

Settings (environment variables):
  PUBLIC_HOST   the public hostname, e.g. mybox.tailnet-name.ts.net  (required when exposed)
  SECRET_PATH   a long random string; the connector URL is https://PUBLIC_HOST/SECRET_PATH/mcp
  PORT          listen port, default 8000
"""
import datetime
import json
import os
import re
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

MCP_PATH = f"/{SECRET_PATH}/mcp"
MAX_LOGGED_BODY = 64 * 1024  # bytes inspected for the MCP method name; never written out


def _safe(value) -> str:
    """Only let short, plain protocol names into the log."""
    if isinstance(value, str) and SECRET_PATH not in value and re.fullmatch(r"[A-Za-z0-9_./$-]{1,64}", value):
        return value
    return "-"


def _describe(body: bytes) -> tuple[str, str]:
    """Return (MCP method, protocol version) from a JSON-RPC body, or "-" for each."""
    try:
        message = json.loads(body)
    except (ValueError, RecursionError):
        return "-", "-"
    if not isinstance(message, dict):
        return "-", "-"
    params = message.get("params")
    version = params.get("protocolVersion") if isinstance(params, dict) else None
    return _safe(message.get("method")), _safe(version)


class ConnectorMiddleware:
    """Answer GET on the MCP path with 405, and log requests without paths or contents.

    This server never sends its own messages, so it has no use for the GET event
    stream, and some tunnels hold that stream's headers back until it times out.
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.inner(scope, receive, send)
            return

        path = scope["path"]
        if path == MCP_PATH:
            target = "mcp"
        elif path.startswith("/.well-known/"):
            target = "well-known"
        else:
            target = "other"

        status = 0
        body = bytearray()

        async def logged_receive():
            message = await receive()
            if message["type"] == "http.request":
                body.extend(message.get("body", b"")[: MAX_LOGGED_BODY - len(body)])
            return message

        async def logged_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            if target == "mcp" and scope["method"] == "GET":
                await logged_send({
                    "type": "http.response.start",
                    "status": 405,
                    "headers": [(b"allow", b"POST"), (b"content-length", b"0")],
                })
                await logged_send({"type": "http.response.body", "body": b""})
            else:
                await self.inner(scope, logged_receive, logged_send)
        finally:
            headers = dict(scope["headers"])
            rpc_method, body_version = _describe(bytes(body))
            header_version = _safe(headers.get(b"mcp-protocol-version", b"").decode("latin-1"))
            now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")
            print(
                f"{now} http={_safe(scope['method'])} target={target} mcp={rpc_method} "
                f"version_header={header_version} version_body={body_version} status={status}",
                flush=True,
            )


app = server.streamable_http_app(
    streamable_http_path=MCP_PATH,
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    ),
)
app = ConnectorMiddleware(app)

if __name__ == "__main__":
    shown_host = PUBLIC_HOST or f"localhost:{PORT}"
    scheme = "https" if PUBLIC_HOST else "http"
    print(f"Connector URL: {scheme}://{shown_host}/{SECRET_PATH}/mcp  (on {socket.gethostname()})", flush=True)
    # uvicorn's own access log prints the full path, which includes the secret.
    uvicorn.run(
        app, host=os.environ.get("BIND", "0.0.0.0"), port=PORT, log_level="info", access_log=False
    )
