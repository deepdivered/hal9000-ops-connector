"""Look-only browser tools: open a page in headless Chrome and report what is there.

The browser is a separate container (`browser`) that only this connector can reach.
Nothing here clicks, types, downloads files or keeps a login: every look uses a
fresh private browser context that is thrown away afterwards.

Settings (environment variables):
  BROWSER_CDP     Chrome's debugging address, default http://browser:9222
  BROWSER_BLOCK   extra addresses to refuse, comma separated. Entries are an IP ("192.168.1.1"),
                  an IP and port ("192.168.1.10:80"), a network ("10.0.0.0/8") or ":port".
                  Set it to hal9000's own address and your router so a page under test cannot
                  steer the browser into the admin pages.
  BROWSER_ALLOW_INTERNET  "1" (default) lets pages on the internet open; "0" refuses them.
"""
import asyncio
import base64
import ipaddress
import json
import os
import socket
from urllib.parse import urlsplit

import httpx
import websockets

CDP = os.environ.get("BROWSER_CDP", "http://browser:9222")
ALLOW_INTERNET = os.environ.get("BROWSER_ALLOW_INTERNET", "1") == "1"
TIME_LIMIT = 30
MAX_TEXT = 20000
MAX_EVENTS = 60

# Always refused, whatever BROWSER_BLOCK says: this machine itself, link-local (cloud metadata),
# the Docker API and SSH ports, and the browser's own debugging port.
ALWAYS_BLOCK_NETS = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "::1/128", "169.254.0.0/16", "fe80::/10", "0.0.0.0/8", "172.16.0.0/12")]
ALWAYS_BLOCK_PORTS = {22, 2375, 2376, 9222}

_lock = asyncio.Semaphore(1)  # one page at a time


class BrowseError(Exception):
    pass


def _parse_block(spec: str):
    nets, hostports, ports = [], set(), set()
    for item in (s.strip() for s in spec.split(",")):
        if not item:
            continue
        if item.startswith(":"):
            ports.add(int(item[1:]))
        elif "/" in item:
            nets.append(ipaddress.ip_network(item, strict=False))
        elif item.count(":") == 1 and "." in item:
            ip, port = item.split(":")
            hostports.add((ipaddress.ip_address(ip), int(port)))
        else:
            nets.append(ipaddress.ip_network(item + ("/128" if ":" in item else "/32")))
    return nets, hostports, ports


EXTRA_NETS, EXTRA_HOSTPORTS, EXTRA_PORTS = _parse_block(os.environ.get("BROWSER_BLOCK", ""))


def _addresses(host: str) -> list:
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        return [ipaddress.ip_address(i[4][0]) for i in socket.getaddrinfo(host, None)]
    except socket.gaierror:
        raise BrowseError(f"cannot find the address of {host!r}")


def check_url(url: str) -> None:
    """Raise BrowseError unless this URL may be opened. Applied to the page and to every request it makes."""
    parts = urlsplit(url)
    if parts.scheme in ("data", "about", "blob"):
        return
    if parts.scheme not in ("http", "https"):
        raise BrowseError(f"only http and https pages can be opened, not {parts.scheme or 'this'}")
    if not parts.hostname:
        raise BrowseError("the address has no host name")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port in ALWAYS_BLOCK_PORTS or port in EXTRA_PORTS:
        raise BrowseError(f"port {port} is blocked")
    for ip in _addresses(parts.hostname):
        if any(ip in n for n in ALWAYS_BLOCK_NETS) or any(ip in n for n in EXTRA_NETS) or (ip, port) in EXTRA_HOSTPORTS:
            raise BrowseError(f"{ip}:{port} is on the blocked list (this machine, admin pages or the Docker API)")
        if not ALLOW_INTERNET and not (ip.is_private or ip.is_link_local):
            raise BrowseError(f"{ip} is on the internet, and internet pages are switched off")


async def _ws_url() -> str:
    """Chrome refuses a debugging request whose Host is a name, so connect by IP."""
    base = urlsplit(CDP)
    ip = socket.gethostbyname(base.hostname)
    async with httpx.AsyncClient(timeout=10) as c:
        info = (await c.get(f"http://{ip}:{base.port or 9222}/json/version")).json()
    return info["webSocketDebuggerUrl"]


class _Session:
    """A throwaway browser context with one page, driven over Chrome's debugging protocol."""

    def __init__(self, ws):
        self.ws, self.n, self.waiting, self.events = ws, 0, {}, []
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            if "id" in msg and msg["id"] in self.waiting:
                self.waiting.pop(msg["id"]).set_result(msg)
            else:
                self.events.append(msg)
                if msg.get("method") == "Fetch.requestPaused":
                    asyncio.create_task(self._gate(msg))

    async def _gate(self, msg):
        p = msg["params"]
        try:
            check_url(p["request"]["url"])
            await self.send("Fetch.continueRequest", {"requestId": p["requestId"]}, session=msg.get("sessionId"))
        except BrowseError as e:
            self.events.append({"blocked": f"{p['request']['url'][:200]}: {e}"})
            await self.send("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "BlockedByClient"}, session=msg.get("sessionId"))
        except Exception:
            pass

    async def send(self, method, params=None, session=None):
        self.n += 1
        fut = asyncio.get_running_loop().create_future()
        self.waiting[self.n] = fut
        msg = {"id": self.n, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        await self.ws.send(json.dumps(msg))
        reply = await fut
        if "error" in reply:
            raise BrowseError(reply["error"].get("message", "browser error"))
        return reply.get("result", {})


async def look(url: str, wait: float = 2.0, width: int = 1280, height: int = 800):
    """Open `url`, return (session, page-session-id, context-id). Caller must call `close`."""
    check_url(url)
    ws = await websockets.connect(await _ws_url(), max_size=32 * 1024 * 1024, open_timeout=10)
    s = _Session(ws)
    try:
        ctx = (await s.send("Target.createBrowserContext"))["browserContextId"]
        target = (await s.send("Target.createTarget", {"url": "about:blank", "browserContextId": ctx}))["targetId"]
        sid = (await s.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
        for m, p in (("Page.enable", {}), ("Runtime.enable", {}), ("Log.enable", {}), ("Network.enable", {}),
                     ("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}),
                     ("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})):
            await s.send(m, p, sid)
        await s.send("Page.navigate", {"url": url}, sid)
        for _ in range(int(TIME_LIMIT * 5)):
            await asyncio.sleep(0.2)
            if any(e.get("method") == "Page.loadEventFired" for e in s.events):
                break
        await asyncio.sleep(max(0.0, min(wait, 10.0)))
        return s, sid, ctx
    except BaseException:
        await close(s, None)
        raise


async def close(s: _Session, ctx) -> None:
    try:
        if ctx:
            await s.send("Target.disposeBrowserContext", {"browserContextId": ctx})
    except Exception:
        pass
    s.reader.cancel()
    await s.ws.close()


async def run(url: str, what: str, **kw):
    async with _lock:
        try:
            async with asyncio.timeout(TIME_LIMIT + 15):
                s, sid, ctx = await look(url, kw.get("wait", 2.0), kw.get("width", 1280), kw.get("height", 800))
                try:
                    return await _collect(s, sid, what, kw)
                finally:
                    await close(s, ctx)
        except TimeoutError:
            raise BrowseError("the page took too long")
        except (OSError, websockets.WebSocketException, httpx.HTTPError) as e:
            raise BrowseError(f"cannot reach the browser container ({type(e).__name__})")


def _summary(s: _Session) -> dict:
    status, failed, blocked, console = None, [], [], []
    for e in s.events:
        m, p = e.get("method"), e.get("params", {})
        if "blocked" in e:
            blocked.append(e["blocked"])
        elif m == "Network.responseReceived" and p.get("type") == "Document" and status is None:
            status = p["response"]["status"]
        elif m == "Network.loadingFailed" and "BLOCKED_BY_CLIENT" not in str(p.get("errorText")) and not p.get("blockedReason"):
            failed.append(f"{p.get('errorText')} ({p.get('type')})")
        elif m == "Runtime.consoleAPICalled":
            console.append(f"{p['type']}: " + " ".join(str(a.get("value", a.get("description", ""))) for a in p["args"])[:300])
        elif m == "Runtime.exceptionThrown":
            console.append("exception: " + str(p["exceptionDetails"].get("exception", {}).get("description", p["exceptionDetails"]["text"]))[:300])
        elif m == "Log.entryAdded":
            console.append(f"{p['entry']['level']}: {p['entry']['text']}"[:300])
    return {"http_status": status, "console": console[:MAX_EVENTS], "failed_requests": failed[:MAX_EVENTS], "blocked_requests": blocked[:MAX_EVENTS]}


async def _collect(s: _Session, sid: str, what: str, kw: dict):
    title = (await s.send("Runtime.evaluate", {"expression": "document.title", "returnByValue": True}, sid))["result"].get("value")
    final = (await s.send("Runtime.evaluate", {"expression": "location.href", "returnByValue": True}, sid))["result"].get("value")
    try:
        check_url(final)
    except BrowseError as e:
        raise BrowseError(f"the page ended up somewhere blocked: {e}")
    base = {"url": final, "title": title}
    if what == "screenshot":
        shot = await s.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": bool(kw.get("full_page"))}, sid)
        return base, base64.b64decode(shot["data"])
    if what == "text":
        text = (await s.send("Runtime.evaluate", {"expression": "document.body ? document.body.innerText : ''", "returnByValue": True}, sid))["result"].get("value") or ""
        limit = max(500, min(int(kw.get("max_chars", MAX_TEXT)), MAX_TEXT))
        return base | {"text": text[:limit], "truncated": len(text) > limit}, None
    return base | _summary(s), None
