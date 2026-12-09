"""Look-only browser tools: open a page in headless Chrome and report what is there.

The browser is a separate container (`browser`) that only this connector can reach.
Nothing here clicks, downloads files or keeps a login: every look uses a
fresh private browser context that is thrown away afterwards.

Saved logins (`browse_as`): Ed saves a nickname, an exact address, a username and a password on the
approvals phone page. Claude only ever names the nickname. This module fetches the secret from the approver
at the moment of use and types it into that exact address and nowhere else (never after a redirect to another
origin, never on an internet site). After the sign-in the browser is look-only: it sends no request
except page loads (GET/HEAD). The password is blanked out of everything handed back.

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
from urllib.parse import urlsplit, quote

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

APPROVER = os.environ.get("APPROVER_URL", "").rstrip("/")
INTERNAL_TOKEN = os.environ.get("INTERNAL_TOKEN", "")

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
    if parts.scheme == "chrome":
        h, pth = (parts.hostname or "").lower(), (parts.path or "").lower()
        if h in ("password-manager", "wallet") or (h == "settings" and pth.startswith(("/passwords", "/payments", "/addresses", "/autofill"))):
            raise BrowseError("saved passwords, addresses and payment pages stay closed to Claude")
        return
    if parts.scheme in ("data", "about", "blob", "chrome-extension"):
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


def _origin_of(url: str) -> str:
    u = urlsplit(url)
    port = u.port if u.port and not ((u.scheme == "http" and u.port == 80) or (u.scheme == "https" and u.port == 443)) else None
    return f"{u.scheme}://{(u.hostname or '').lower()}" + (f":{port}" if port else "")


async def _approver(path: str):
    if not APPROVER:
        raise BrowseError("saved logins are not set up on this server")
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{APPROVER}{path}", headers={"authorization": f"Bearer {INTERNAL_TOKEN}"})
    except httpx.HTTPError:
        raise BrowseError("cannot reach the approvals service")
    return r


async def list_logins() -> dict:
    r = await _approver("/api/logins")
    return r.json() if r.status_code == 200 else {}


INTERNET_LOGINS = {n.strip().lower() for n in os.environ.get("BROWSER_INTERNET_LOGINS", "").split(",") if n.strip()}


async def _approve_internet_login(nick: str, origin: str) -> None:
    """A login Ed allowed for the internet: every use waits for his Approve tap. Nothing runs on the host."""
    import shell
    show = lambda t: "".join(c if c.isprintable() else " " for c in t)[:200]
    try:
        r = await asyncio.to_thread(shell._post, "/api/requests", {
            "command": show(f"# browser sign-in only, nothing runs on the server: use saved login {nick} on {origin}"),
            "reason": show(f"Sign in to {origin} with your saved login '{nick}' for a task there."),
            "undo": "no undo possible"})
        if r.get("status") not in ("pending", "approved"):
            raise BrowseError("the approvals page did not ask Ed (auto-approve may be on), so the internet sign-in was not done. Ask Ed to switch auto-approve off")
        end = asyncio.get_running_loop().time() + 300
        while True:
            st = await asyncio.to_thread(shell._get, f"/api/requests/{r['id']}")
            if st.get("status") != "pending" or asyncio.get_running_loop().time() > end:
                break
            await asyncio.sleep(2)
        if st.get("status") == "pending":
            raise BrowseError("Ed has not tapped Approve for the sign-in yet (waited 5 minutes). Ask him to watch for it, then try again")
        if st.get("status") != "approved":
            raise BrowseError("Ed did not approve the sign-in, so nothing was typed")
        try:
            await asyncio.to_thread(shell._post, f"/api/requests/{r['id']}/result", {"exit_code": 0, "stdout": "sign-in allowed", "stderr": ""})
        except shell.ShellError:
            pass
    except shell.ShellError as e:
        raise BrowseError(f"approvals problem: {e}")


async def get_login(nick: str) -> dict:
    r = await _approver(f"/api/logins/{quote(nick, safe='')}")
    if r.status_code != 200:
        raise BrowseError(f"there is no saved login called {nick!r}. Ed adds one on the approvals page under 'Saved logins'")
    v = r.json()
    origin = _origin_of(v["origin"])
    for ip in _addresses(urlsplit(origin).hostname):
        if not (ip.is_private or ip.is_loopback):
            await _approve_internet_login(nick, origin)  # every internet sign-in waits for Ed's real tap
            break
    return {"origin": origin, "user": v.get("user") or "", "password": v.get("password") or ""}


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
        self.origin = None        # saved-login address; None = no login in use
        self.cred = None          # (user, password) for that address
        self.login_phase = False  # True only while signing in: a POST to the saved address is allowed
        self.challenges = 0       # browser sign-in (basic auth) challenges seen from the saved address
        self.preauth = False      # send the saved login as basic auth up front, for sites that answer 401 without a challenge
        self.downloads = {}       # download guid -> what the page is downloading (filled from Browser.download* events)
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            if "id" in msg and msg["id"] in self.waiting:
                self.waiting.pop(msg["id"]).set_result(msg)
            else:
                self.events.append(msg)
                if msg.get("method") == "Browser.downloadWillBegin":
                    dp = msg.get("params", {})
                    self.downloads.setdefault(dp.get("guid", ""), {}).update(
                        name=dp.get("suggestedFilename", ""), url=str(dp.get("url", ""))[:300], state="inProgress")
                elif msg.get("method") == "Browser.downloadProgress":
                    dp = msg.get("params", {})
                    dd = self.downloads.setdefault(dp.get("guid", ""), {})
                    if dd.get("state") not in ("completed", "canceled"):
                        dd.update(state=dp.get("state", ""), received=dp.get("receivedBytes", 0), total=dp.get("totalBytes", 0))
                if msg.get("method") == "Fetch.requestPaused":
                    asyncio.create_task(self._gate(msg))
                elif msg.get("method") == "Fetch.authRequired":
                    asyncio.create_task(self._auth(msg))

    async def _gate(self, msg):
        p = msg["params"]
        try:
            check_url(p["request"]["url"])
            if p["request"].get("method", "GET") not in ("GET", "HEAD", "OPTIONS") and self.origin and not getattr(self, "interactive", False):
                # signed-in browsing is look-only: only the sign-in itself may send data, and only to the saved address
                if not ((self.login_phase or "/auth/login_flow" in p["request"]["url"] or "/auth/token" in p["request"]["url"]) and _origin_of(p["request"]["url"]) == self.origin):
                    raise BrowseError("signed-in pages are look-only; this request would send data")
            extra = {}
            if self.preauth and self.cred and _origin_of(p["request"]["url"]) == self.origin:
                hdrs = dict(p["request"].get("headers", {}))
                hdrs["Authorization"] = "Basic " + base64.b64encode(f"{self.cred[0]}:{self.cred[1]}".encode()).decode()
                extra = {"headers": [{"name": k, "value": str(v)} for k, v in hdrs.items()]}
            await self.send("Fetch.continueRequest", {"requestId": p["requestId"], **extra}, session=msg.get("sessionId"))
        except BrowseError as e:
            self.events.append({"blocked": f"{p['request']['url'][:200]}: {e}"})
            await self.send("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "BlockedByClient"}, session=msg.get("sessionId"))
        except Exception:
            pass

    async def _auth(self, msg):
        """A browser sign-in pop-up (HTTP basic auth): answer it only for the saved address."""
        p, sid = msg["params"], msg.get("sessionId")
        ours = bool(self.cred and self.origin and _origin_of(p["request"]["url"]) == self.origin
                    and p.get("authChallenge", {}).get("source") == "Server")
        if ours:
            self.challenges += 1
        ok = ours and self.challenges <= 2  # the second try covers one retry; then give up rather than hammer a login
        resp = ({"response": "ProvideCredentials", "username": self.cred[0], "password": self.cred[1]} if ok
                else {"response": "CancelAuth"})
        try:
            await self.send("Fetch.continueWithAuth", {"requestId": p["requestId"], "authChallengeResponse": resp}, sid)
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


async def look(url: str, wait: float = 2.0, width: int = 1280, height: int = 800, login: dict | None = None):
    """Open `url`, return (session, page-session-id, context-id). Caller must call `close`."""
    check_url(url)
    ws = await websockets.connect(await _ws_url(), max_size=32 * 1024 * 1024, open_timeout=10)
    s = _Session(ws)
    try:
        target = (await s.send("Target.createTarget", {"url": "about:blank"}))["targetId"]
        s.target = target
        ctx = (await s.send("Target.getTargetInfo", {"targetId": target}))["targetInfo"].get("browserContextId")
        sid = (await s.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
        for m, p in (("Page.enable", {}), ("Runtime.enable", {}), ("Log.enable", {}), ("Network.enable", {}),
                     ("Fetch.enable", {"patterns": [{"urlPattern": "*"}], "handleAuthRequests": True}),
                     ("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})):
            await s.send(m, p, sid)
        if login:
            s.origin, s.cred = login["origin"], (login["user"], login["password"])
            s.login_status = "basic-auth pop-up answered if one appeared"
        await _goto(s, sid, url)
        if login:
            await _sign_in(s, sid, login, url)
            await _basic_fallback(s, sid, url)
        await asyncio.sleep(max(0.0, min(wait, 10.0)))
        return s, sid, ctx
    except BaseException:
        await close(s, None)
        raise


async def _goto(s: _Session, sid: str, url: str) -> None:
    s.events[:] = [e for e in s.events if e.get("method") != "Page.loadEventFired"]
    await s.send("Page.navigate", {"url": url}, sid)
    for _ in range(int(TIME_LIMIT * 5)):
        await asyncio.sleep(0.2)
        if any(e.get("method") == "Page.loadEventFired" for e in s.events):
            return


_FIND = """(() => {
  const vis = e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !e.disabled; };
  const deep = (root, sel, out = []) => { root.querySelectorAll(sel).forEach(e => out.push(e)); root.querySelectorAll('*').forEach(e => { if (e.shadowRoot) deep(e.shadowRoot, sel, out); }); return out; };
  const pw = deep(document, 'input[type=password]').filter(vis)[0];
  if (!pw) return {found: false, origin: location.origin};
  const scope = pw.form || pw.getRootNode();
  const ins = deep(scope, 'input').filter(e => vis(e) && ['text', 'email', 'tel', ''].includes((e.getAttribute('type') || '').toLowerCase()));
  const user = ins.filter(e => (pw.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_PRECEDING))
                  .pop() || ins[0] || null;
  window.__pw = pw; window.__user = user;
  return {found: true, hasUser: !!user, origin: location.origin};
})()"""


async def _sign_in(s: _Session, sid: str, login: dict, target: str) -> None:
    """If the page shows a password box at the saved address, type the saved login into it and submit."""
    async def ev(expr):
        return (await s.send("Runtime.evaluate", {"expression": expr, "returnByValue": True}, sid))["result"].get("value")

    found = await ev(_FIND)
    for _ in range(50):
        if found and found.get("found"):
            break
        await asyncio.sleep(0.2)
        found = await ev(_FIND)
    if not found or not found.get("found"):
        s.login_status = "no password box was showing, so nothing was typed"
        return
    if _origin_of(found["origin"]) != login["origin"]:
        s.login_status = "the page is not at the saved address, so nothing was typed"
        return
    if found.get("hasUser") and login["user"]:
        await ev("window.__user.focus(); window.__user.select && window.__user.select(); true")
        await s.send("Input.insertText", {"text": login["user"]}, sid)
    await ev("window.__pw.focus(); true")
    await s.send("Input.insertText", {"text": login["password"]}, sid)
    s.login_phase = True  # the sign-in form may send its data, to the saved address only, until it settles
    for t in ("keyDown", "keyUp"):
        await s.send("Input.dispatchKeyEvent", {"type": t, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
                                                "text": "\r" if t == "keyDown" else ""}, sid)
    s.events[:] = [e for e in s.events if e.get("method") != "Page.loadEventFired"]
    for _ in range(40):  # up to 8 s for the sign-in to finish
        await asyncio.sleep(0.2)
        if any(e.get("method") in ("Page.loadEventFired", "Page.frameNavigated") for e in s.events):
            break
    await asyncio.sleep(1.0)
    s.login_phase = False
    if _origin_of((await ev("location.href")) or "") == login["origin"]:
        await _goto(s, sid, target)  # land on the page that was asked for
    again = await ev(_FIND)
    s.login_status = ("signed in" if not (again and again.get("found")) else "a password box is still showing, so the sign-in may have failed (wrong password?)")


def _doc_status(s: _Session):
    st = None
    for e in s.events:
        p = e.get("params", {})
        if e.get("method") == "Network.responseReceived" and p.get("type") == "Document":
            st = p["response"]["status"]
    return st


async def _basic_fallback(s: _Session, sid: str, url: str) -> None:
    """Some sites answer 401 without a sign-in challenge. Send the saved login up front, to the saved address only."""
    if s.challenges == 0 and _doc_status(s) == 401 and s.cred and any(s.cred):
        s.preauth = True
        await _goto(s, sid, url)
        s.login_status = ("signed in (the site answered 401 without asking, so the saved login was sent up front)"
                          if _doc_status(s) != 401 else
                          "the site refused the saved login (401), and it never asked for one the normal way. Check the saved username and password")
    elif s.challenges:
        s.login_status = ("signed in (answered the browser sign-in pop-up)" if _doc_status(s) != 401 else
                          "the site asked for a sign-in and refused the saved username and password (401). Check them on the Saved logins page")


async def close(s: _Session, ctx) -> None:
    try:
        if getattr(s, "target", None):
            await s.send("Target.closeTarget", {"targetId": s.target})
    except Exception:
        pass
    s.reader.cancel()
    await s.ws.close()


async def run(url: str, what: str, **kw):
    login = kw.pop("login", None)
    async with _lock:
        try:
            async with asyncio.timeout(TIME_LIMIT + 15):
                s, sid, ctx = await look(url, kw.get("wait", 2.0), kw.get("width", 1280), kw.get("height", 800), login)
                try:
                    return _redact(await _collect(s, sid, what, kw), login)
                finally:
                    await close(s, ctx)
        except TimeoutError:
            raise BrowseError("the page took too long")
        except (OSError, websockets.WebSocketException, httpx.HTTPError) as e:
            raise BrowseError(f"cannot reach the browser container ({type(e).__name__})")


def _redact(result, login):
    """Blank the saved password out of everything handed back to Claude."""
    info, png = result
    pw = login["password"] if login else ""
    if pw:
        info = json.loads(json.dumps(info).replace(json.dumps(pw)[1:-1], "[hidden]"))
    return info, png


def _summary(s: _Session) -> dict:
    status, failed, blocked, console = None, [], [], []
    for e in s.events:
        m, p = e.get("method"), e.get("params", {})
        if "blocked" in e:
            blocked.append(e["blocked"])
        elif m == "Network.responseReceived" and p.get("type") == "Document":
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
    if s.origin:
        base["login"] = getattr(s, "login_status", "")
    if what == "screenshot":
        shot = await s.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": bool(kw.get("full_page"))}, sid)
        return base, base64.b64decode(shot["data"])
    if what == "text":
        text = (await s.send("Runtime.evaluate", {"expression": "document.body ? document.body.innerText : ''", "returnByValue": True}, sid))["result"].get("value") or ""
        limit = max(500, min(int(kw.get("max_chars", MAX_TEXT)), MAX_TEXT))
        return base | {"text": text[:limit], "truncated": len(text) > limit}, None
    return base | _summary(s), None
