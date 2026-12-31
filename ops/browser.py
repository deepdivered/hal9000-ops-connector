"""Look-only browser tools: open a page in headless Chrome and report what is there.

There can be two browsers. HEADLESS_CDP is a small headless one with no screen, no saved profile and no sign-ins; plain
looks (no saved login) try it first because it is cheap. BROWSER_CDP is the server browser; it is used for saved
logins, for tabs, when asked (signed_in), and when a site turns the headless one away or it is not running.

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
  HEADLESS_CDP    debugging address of the headless browser, e.g. http://headless:9223. Empty = only BROWSER_CDP is used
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
import time
from urllib.parse import urlsplit, quote

import httpx
import websockets

CDP = os.environ.get("BROWSER_CDP", "http://browser:9222")
HEADLESS = os.environ.get("HEADLESS_CDP", "").strip()
ALLOW_INTERNET = os.environ.get("BROWSER_ALLOW_INTERNET", "1") == "1"
TIME_LIMIT = 30
MAX_TEXT = 20000
MAX_EVENTS = 60

# Always refused, whatever BROWSER_BLOCK says: this machine itself, link-local (cloud metadata),
# the Docker API and SSH ports, and the browser's own debugging port.
ALWAYS_BLOCK_NETS = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "::1/128", "169.254.0.0/16", "fe80::/10", "0.0.0.0/8", "172.16.0.0/12")]
ALWAYS_BLOCK_PORTS = {22, 2375, 2376, 9222, 9223}

APPROVER = os.environ.get("APPROVER_URL", "").rstrip("/")
INTERNAL_TOKEN = os.environ.get("INTERNAL_TOKEN", "")

_lock = asyncio.Semaphore(1)  # one page at a time
_headless_lock = asyncio.Semaphore(2)
HEADLESS_LIMIT = 30           # seconds for one headless look, then the server browser gets its turn
HEADLESS_LOAD = 12            # seconds to wait for a page's load event in the headless browser

# Tabs this connector opened, kept in a file so they can still be closed after a restart or a dropped link.
# Only tabs on this list are ever closed by the sweep; tabs Ed opens himself are never touched.
TRACK_FILE = os.environ.get("BROWSER_TRACK_FILE", "/browser-files/downloads/.connector-tabs.json")
ACTIVE: set = set()          # targets in use right now (open tab-tool tabs and one-shot looks)
_last_sweep = 0.0


def _track_load() -> set:
    try:
        with open(TRACK_FILE) as f:
            return set(json.load(f))
    except Exception:
        return set()


def _track_save(ids: set) -> None:
    try:
        tmp = TRACK_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(sorted(ids), f)
        os.replace(tmp, TRACK_FILE)
    except Exception:
        pass


def _track(tid: str, add: bool) -> None:
    ids = _track_load()
    (ids.add if add else ids.discard)(tid)
    _track_save(ids)


async def close_target_http(tid: str) -> None:
    """Close a tab through Chrome's plain HTTP endpoint: works even when the debugging link for it has dropped."""
    if not tid:
        return
    try:
        base = urlsplit(CDP)
        ip = socket.gethostbyname(base.hostname)
        async with httpx.AsyncClient(timeout=10) as c:
            await c.get(f"http://{ip}:{base.port or 9222}/json/close/{tid}")
    except Exception:
        pass


async def sweep(force: bool = False) -> int:
    """Close tabs this connector opened earlier but no longer uses (left by a restart or a dropped link)."""
    global _last_sweep
    if not force and time.monotonic() - _last_sweep < 300:
        return 0
    _last_sweep = time.monotonic()
    stale = _track_load() - ACTIVE
    for tid in stale:
        await close_target_http(tid)
    if stale:
        _track_save(_track_load() - stale)
    return len(stale)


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
    return {"origin": origin, "user": v.get("user") or "", "password": v.get("password") or "", "google": (v.get("google") or "").lower()}


async def _ws_url(cdp: str = "") -> str:
    """Chrome refuses a debugging request whose Host is a name, so connect by IP."""
    base = urlsplit(cdp or CDP)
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
            if p.get("resourceType") in getattr(self, "skip_types", ()):   # text looks need no pictures, fonts or video
                await self.send("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "BlockedByClient"}, session=msg.get("sessionId"))
                return
            if p["request"].get("method", "GET") not in ("GET", "HEAD", "OPTIONS") and self.origin and not getattr(self, "interactive", False):
                # signed-in browsing is look-only: only the sign-in itself may send data, and only to the saved address
                gok = getattr(self, "google_phase", False) and _origin_of(p["request"]["url"]) in (self.origin, "https://accounts.google.com")
                if not gok and not ((self.login_phase or "/auth/login_flow" in p["request"]["url"] or "/auth/token" in p["request"]["url"]) and _origin_of(p["request"]["url"]) == self.origin):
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
    await sweep()
    ws = await websockets.connect(await _ws_url(), max_size=32 * 1024 * 1024, open_timeout=10)
    s = _Session(ws)
    try:
        target = (await s.send("Target.createTarget", {"url": "about:blank"}))["targetId"]
        s.target = target
        ACTIVE.add(target)
        _track(target, True)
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
        if login and login.get("google"):
            await _google_sign_in(s, sid, login, url)
        elif login:
            await _sign_in(s, sid, login, url)
            await _basic_fallback(s, sid, url)
        await asyncio.sleep(max(0.0, min(wait, 10.0)))
        return s, sid, ctx
    except BaseException:
        await close(s, None)
        raise


# A new window opened by a page could not be seen or guarded in the headless browser, so links meant for one open in the same tab.
_SAME_TAB = """(() => {
  document.addEventListener('click', e => { const a = e.target && e.target.closest && e.target.closest('a[target],area[target]'); if (a) a.removeAttribute('target'); }, true);
  document.addEventListener('submit', e => { if (e.target && e.target.removeAttribute) e.target.removeAttribute('target'); }, true);
  window.open = u => { if (u) location.href = u; return null; };
})()"""


async def look_headless(url: str, wait: float = 2.0, width: int = 1280, height: int = 800, text_only: bool = False, login: dict | None = None):
    """Like `look`, in the headless browser: a private context that Chrome throws away when the link closes."""
    check_url(url)
    ws = await websockets.connect(await _ws_url(HEADLESS), max_size=32 * 1024 * 1024, open_timeout=5)
    s = _Session(ws)
    s.headless = True
    if text_only:
        s.skip_types = ("Image", "Media", "Font")
    try:
        ctx = (await s.send("Target.createBrowserContext", {"disposeOnDetach": True}))["browserContextId"]
        s.target = (await s.send("Target.createTarget", {"url": "about:blank", "browserContextId": ctx}))["targetId"]
        sid = (await s.send("Target.attachToTarget", {"targetId": s.target, "flatten": True}))["sessionId"]
        for m, p in (("Page.enable", {}), ("Runtime.enable", {}), ("Log.enable", {}), ("Network.enable", {}),
                     ("Fetch.enable", {"patterns": [{"urlPattern": "*"}], "handleAuthRequests": True}),
                     ("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})):
            await s.send(m, p, sid)
        await s.send("Page.addScriptToEvaluateOnNewDocument", {"source": _SAME_TAB}, sid)
        if login:
            s.origin, s.cred = login["origin"], (login["user"], login["password"])
            s.login_status = "basic-auth pop-up answered if one appeared"
        await _goto(s, sid, url, HEADLESS_LOAD)
        if login:
            await _sign_in(s, sid, login, url)
            await _basic_fallback(s, sid, url)
        await asyncio.sleep(max(0.0, min(wait, 10.0)))
        return s, sid, ctx
    except BaseException:
        await close_headless(s)
        raise


async def close_headless(s: _Session) -> None:
    s.reader.cancel()
    try:
        await s.ws.close()        # the private context goes with the link
    except Exception:
        pass


_TURNED_AWAY = ("just a moment", "attention required", "verify you are human", "verifying you are human", "are you a robot",
                "access denied", "checking your browser", "enable javascript and cookies to continue", "unusual traffic", "pardon our interruption")


async def _turned_away(s: _Session, sid: str) -> str:
    """Why the headless browser did not get the real page, or an empty string when it did."""
    status = None
    for e in s.events:
        p = e.get("params", {})
        if e.get("method") == "Network.responseReceived" and p.get("type") == "Document" and p.get("frameId") == s.target:
            status = p["response"]["status"]
    if status in (403, 429, 503):
        return f"the site answered {status}"
    seen = (await s.send("Runtime.evaluate", {"returnByValue": True, "expression":
            "[document.title, document.body ? document.body.innerText.slice(0, 1500) : '', location.href]"}, sid))["result"].get("value") or ["", "", ""]
    if str(seen[2]).startswith("chrome-error:"):
        return "the page did not load"
    text = f"{seen[0]} {seen[1]}".lower()
    if len(text) < 1200 and any(k in text for k in _TURNED_AWAY):
        return "the site asked for a human check"
    return ""


async def _goto(s: _Session, sid: str, url: str, limit: float = TIME_LIMIT) -> None:
    s.events[:] = [e for e in s.events if e.get("method") != "Page.loadEventFired"]
    await s.send("Page.navigate", {"url": url}, sid)
    for _ in range(int(limit * 5)):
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


_GBTN = r"""(() => {
  const vis = e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const deep = (root, sel, out = []) => { root.querySelectorAll(sel).forEach(e => out.push(e)); root.querySelectorAll('*').forEach(e => { if (e.shadowRoot) deep(e.shadowRoot, sel, out); }); return out; };
  let el = deep(document, 'iframe[src*="accounts.google.com/gsi/button"]').filter(vis)[0];
  if (!el) {
    const re = /(sign|log)\s*in with google|continue with google|sign up with google/i;
    const c = deep(document, 'button,a,[role=button],div,span').filter(e => vis(e) && re.test((e.innerText || e.getAttribute('aria-label') || '').trim()) && (e.innerText || '').length < 60);
    c.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
    el = c[0];
  }
  if (!el) return null;
  el.scrollIntoView({block: 'center'});
  const r = el.getBoundingClientRect();
  return {x: r.left + r.width / 2, y: r.top + r.height / 2};
})()"""

_GPICK = r"""((email) => {
  const t = (document.body ? document.body.innerText : '').toLowerCase();
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  let el = [...document.querySelectorAll('[data-identifier],[data-email]')].filter(e => vis(e) &&
           ((e.getAttribute('data-identifier') || e.getAttribute('data-email') || '').toLowerCase() === email))[0];
  if (!el) el = [...document.querySelectorAll('li,div[role=link],div[role=button]')].filter(e => vis(e) && (e.innerText || '').toLowerCase().includes(email) && (e.innerText || '').length < 120)
                  .sort((a, b) => a.innerText.length - b.innerText.length)[0];
  let pt = null;
  if (el) { el.scrollIntoView({block: 'center'}); const r = el.getBoundingClientRect(); pt = {x: r.left + r.width / 2, y: r.top + r.height / 2}; }
  return {host: location.hostname, text: t.slice(0, 1500), pick: pt};
})"""


async def _click_at(s: _Session, sid: str, x: float, y: float) -> None:
    for t in ("mouseMoved", "mousePressed", "mouseReleased"):
        await s.send("Input.dispatchMouseEvent", {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1}, sid)


def _google_needs(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ("enter your password", "2-step verification", "verify it", "check your phone", "get a verification code",
                            "security key", "passkey", "try another way", "enter a code", "email or phone")):
        return "Google needs Ed (password, code or phone tap)"
    if any(k in t for k in ("wants access to your google account", "wants to access your google account", "to continue to", "sign in to")) and \
            ("continue" in t or "allow" in t):
        return "Google is asking Ed to share his account with this site for the first time"
    return ""


async def _google_sign_in(s: _Session, sid: str, login: dict, target: str) -> None:
    """Saved login set to 'Sign in with Google': click the site's Google button and pick the saved account.
    The server browser is already signed in to Ed's Google accounts, so no password is typed. Anything Google
    asks beyond picking the account (password, code, phone tap, first-time sharing) is left open for Ed."""
    email = login["google"]

    async def ev(expr, sess=sid):
        return (await s.send("Runtime.evaluate", {"expression": expr, "returnByValue": True}, sess))["result"].get("value")

    async def here():
        return _origin_of((await ev("location.href")) or "")

    if await here() != login["origin"]:
        s.login_status = "the page is not at the saved address, so Google sign-in was not started"
        return
    pt = None
    for _ in range(25):
        pt = await ev(_GBTN)
        if pt:
            break
        await asyncio.sleep(0.2)
    if not pt:
        s.login_status = "no Sign in with Google button showing (probably already signed in)"
        return
    s.google_phase = True
    before = {t["targetId"] for t in (await s.send("Target.getTargets", {}))["targetInfos"]}
    await _click_at(s, sid, pt["x"], pt["y"])
    where, wsid = None, None
    for _ in range(50):  # up to 10 s for Google's page or pop-up window
        await asyncio.sleep(0.2)
        if (await here()) == "https://accounts.google.com":
            where, wsid = "page", sid
            break
        for t in (await s.send("Target.getTargets", {}))["targetInfos"]:
            if t["targetId"] not in before and t.get("type") == "page" and "accounts.google.com" in t.get("url", ""):
                wsid = (await s.send("Target.attachToTarget", {"targetId": t["targetId"], "flatten": True}))["sessionId"]
                where = "pop-up"
                break
        if where:
            break
    if not where:
        s.google_phase = False
        s.login_status = ("clicked Sign in with Google" + (", and the site signed in by itself" if (await here()) == login["origin"] else "") +
                          "; Google's account page did not appear")
        return
    status, picks = "", 0
    for _ in range(12):  # a few Google steps, at most a few steps
        await asyncio.sleep(0.8)
        try:
            g = await ev(_GPICK + "(%s)" % json.dumps(email), wsid)
        except Exception:
            g = None
        if not g:  # the pop-up closed: Google finished
            break
        if g["host"] != "accounts.google.com":
            break
        need = _google_needs(g["text"])
        if need:
            status = need + "; the Google " + where + " is open in the server browser for him to finish"
            break
        if g.get("pick"):
            picks += 1
            if picks > 2:
                status = "Google kept showing the account list after picking " + email + "; the Google " + where + " is open in the server browser"
                break
            await _click_at(s, wsid, g["pick"]["x"], g["pick"]["y"])
            await asyncio.sleep(2.0)
        elif "choose an account" in g["text"]:
            status = email + " is not in Google's account list in the server browser (Ed needs to add it there)"
            break
    s.google_phase = False
    if status:
        s.login_status = status
        return
    for _ in range(30):
        if (await here()) == login["origin"]:
            break
        await asyncio.sleep(0.3)
    if (await here()) == login["origin"]:
        await _goto(s, sid, target)
        s.login_status = "signed in with Google as " + email
    else:
        s.login_status = "picked Google account %s, but the page has not come back to the saved address yet" % email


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
    if getattr(s, "headless", False):
        return await close_headless(s)
    tid = getattr(s, "target", None)
    closed = False
    try:
        if tid and not s.reader.done():
            await asyncio.wait_for(s.send("Target.closeTarget", {"targetId": tid}), 8)
            closed = True
    except Exception:
        pass
    if tid and not closed:
        await close_target_http(tid)       # the debugging link is gone or stuck: close it the plain way
    if tid:
        ACTIVE.discard(tid)
        _track(tid, False)
    s.reader.cancel()
    try:
        await s.ws.close()
    except Exception:
        pass


async def _run_headless(url: str, what: str, login, kw: dict):
    """(result, "") from the headless browser, or (None, why it could not do this one)."""
    try:
        async with _headless_lock, asyncio.timeout(HEADLESS_LIMIT + (20 if login else 0)):
            s, sid, _ = await look_headless(url, kw.get("wait", 2.0), kw.get("width", 1280), kw.get("height", 800), what in ("text", "pick"), login)
            try:
                why = await _turned_away(s, sid)
                if why:
                    return None, why
                return _redact(await _collect(s, sid, what, kw), login), ""
            finally:
                await close_headless(s)
    except TimeoutError:
        return None, "the page took too long"
    except (OSError, KeyError, ValueError, websockets.WebSocketException, httpx.HTTPError) as e:
        return None, f"the headless browser is not answering ({type(e).__name__})"


async def run(url: str, what: str, **kw):
    login = kw.pop("login", None)
    signed_in = kw.pop("signed_in", False)
    fallback = kw.pop("fallback", True)
    if HEADLESS and not signed_in and not (login and login.get("google")):
        check_url(url)
        res, why = await _run_headless(url, what, login, kw)
        if res:
            res[0]["browser"] = "headless"
            return res
        if not fallback:
            raise BrowseError(f"the headless browser could not do this one: {why}")
        res = await _run_server(url, what, login, kw)
        res[0]["browser"] = f"visible server browser (headless could not do this one: {why})"
        return res
    return await _run_server(url, what, login, kw)


async def _run_server(url: str, what: str, login, kw: dict):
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


_PICK = r"""((sel, attr, links, max, chars) => {
  const clean = t => String(t || '').replace(/\s+/g, ' ').trim().slice(0, 500);
  let els; try { els = [...document.querySelectorAll(sel || (links ? 'a[href]' : 'body'))]; } catch (e) { return {bad: String(e.message)}; }
  const total = els.length;
  const out = els.slice(0, max).map(e => {
    if (/^(password)$/i.test(e.type || '')) return '[hidden]';
    if (attr) return e.hasAttribute(attr) ? clean(e.getAttribute(attr)) : null;
    if (links) { const a = e.closest('a[href]') || e.querySelector('a[href]'); return {text: clean(e.innerText), href: a ? a.href : null}; }
    return sel ? clean(e.innerText || e.textContent) : String(e.innerText || '').slice(0, chars); });
  return {total, items: out};
})"""


async def _wait_for(s: _Session, sid: str, sel: str, seconds: float = 10.0) -> bool:
    for _ in range(int(seconds * 4)):
        r = await s.send("Runtime.evaluate", {"returnByValue": True, "expression": f"!!document.querySelector({json.dumps(sel)})"}, sid)
        if "exceptionDetails" in r:
            raise BrowseError(f"{sel!r} is not a valid CSS selector")
        if r["result"].get("value"):
            return True
        await asyncio.sleep(0.25)
    return False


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
    if what == "pick":
        found = await _wait_for(s, sid, kw["wait_for"]) if kw.get("wait_for") else None
        args = json.dumps([kw.get("selector") or "", kw.get("attribute") or "", bool(kw.get("links")), max(1, min(int(kw.get("max_items", 30)), 200)),
                           max(500, min(int(kw.get("max_chars", 4000)), MAX_TEXT)) * 3 // 4])
        r = (await s.send("Runtime.evaluate", {"expression": f"{_PICK}(...{args})", "returnByValue": True}, sid))["result"].get("value") or {}
        if r.get("bad"):
            raise BrowseError(f"not a valid CSS selector: {r['bad'][:200]}")
        items, left = [], max(500, min(int(kw.get("max_chars", 4000)), MAX_TEXT))
        for i in r.get("items", []):
            left -= len(json.dumps(i, ensure_ascii=False))
            if left < 0:
                break
            items.append(i)
        res = {"matches": r.get("total", 0), "returned": len(items), "items": items}
        return base | ({"wait_for_found": found} if found is not None else {}) | res, None
    if what == "text":
        text = (await s.send("Runtime.evaluate", {"expression": "document.body ? document.body.innerText : ''", "returnByValue": True}, sid))["result"].get("value") or ""
        limit = max(500, min(int(kw.get("max_chars", MAX_TEXT)), MAX_TEXT))
        return base | {"text": text[:limit], "truncated": len(text) > limit}, None
    return base | _summary(s), None
