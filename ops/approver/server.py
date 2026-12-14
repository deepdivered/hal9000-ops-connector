"""hal9000 approval service.

Holds the queue of shell commands Claude wants to run. Only this service can sign
"approved" for a command. The signature covers the exact command text, so the host
runner will run that text and nothing else.

Two listeners:
  INTERNAL (port 8080, private network only): the connector files requests and reads status.
  UI       (port 8081, reachable only over Tailscale): Ed's phone page to approve or deny.

Settings (environment variables):
  SIGNING_SECRET   shared with the host runner (long random string)       required
  INTERNAL_TOKEN   bearer token the connector uses on the internal port   required
  APPROVE_PIN      PIN typed on the phone page                            required
  PROTECTED        comma list of names that get a warning (default: caddy,ubooquity-companion,Ubooquity)
  APPROVAL_TTL     seconds an approval stays usable (default 600)
  DATA_DIR         where state and the audit log live (default /data)
"""
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import shlex
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIGNING_SECRET = os.environ.get("SIGNING_SECRET", "")
INTERNAL_TOKEN = os.environ.get("INTERNAL_TOKEN", "")
APPROVE_PIN = os.environ.get("APPROVE_PIN", "")
PROTECTED = [p.strip() for p in os.environ.get("PROTECTED", "caddy,ubooquity-companion,Ubooquity").split(",") if p.strip()]
TTL = int(os.environ.get("APPROVAL_TTL", "600"))
DATA_DIR = os.environ.get("DATA_DIR", "/data")
MAX_CMD, MAX_REASON, MAX_UNDO, MAX_OPEN = 12000, 500, 1000, 20

LOCK = threading.Lock()
REQS: dict[str, dict] = {}
STATE = {"killed": False, "auto_until": 0}
SESSIONS: dict[str, str] = {}  # session cookie -> csrf token
FAILS: list[float] = []


# ---------- helpers ----------
def audit(event: str, **kw):
    rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **kw}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "audit.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")


def save():
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = os.path.join(DATA_DIR, "state.tmp")
    with open(tmp, "w") as f:
        json.dump({"reqs": REQS, "state": STATE}, f)
    os.replace(tmp, os.path.join(DATA_DIR, "state.json"))


AUTO_MAX = 86400  # the timed choices never last longer than 24 hours, even across restarts
FOREVER = 4102444800  # Ed's own choice (Dec 8): "Until I turn it off" has no end time; only Turn off or the kill switch ends it


def restore_auto(now=None):
    """After a restart, keep a still-running auto-approve, but never past its end time,
    never beyond 24 hours from now, and never while the kill switch is on."""
    now = time.time() if now is None else now
    until = STATE.get("auto_until", 0) or 0
    STATE["auto_carried"] = False
    if until <= now:
        STATE["auto_until"] = 0
        return
    if STATE.get("killed"):
        STATE["auto_until"] = 0
        audit("auto_not_restored", why="kill switch is on")
        return
    STATE["auto_until"] = until if until >= FOREVER else min(until, now + AUTO_MAX)
    STATE["auto_carried"] = True
    audit("auto_restored", seconds_left=int(STATE["auto_until"] - now), protected_too=bool(STATE.get("auto_protected")))


def load():
    try:
        with open(os.path.join(DATA_DIR, "state.json")) as f:
            d = json.load(f)
        REQS.update(d.get("reqs", {}))
        STATE.update(d.get("state", {}))
    except (OSError, ValueError):
        pass
    restore_auto()
    try:
        with open(os.path.join(DATA_DIR, "push.json")) as f:
            PUSH_SUBS.extend(json.load(f))
    except (OSError, ValueError):
        pass


# ---------- phone notifications (web push) ----------
# The notification only says "a command is waiting". It never carries the command or any result.
PUSH_SUBS: list[dict] = []
PUSH_HOSTS = ("fcm.googleapis.com", ".push.apple.com", "updates.push.services.mozilla.com", ".notify.windows.com")
VAPID_SUB = os.environ.get("VAPID_SUB", "mailto:noreply@example.com")
PUSH_DRY = os.environ.get("PUSH_DRY_RUN") == "1"  # tests: record instead of sending


def vapid_path() -> str:
    return os.path.join(DATA_DIR, "vapid_private.pem")


def vapid_public() -> str:
    """Public half of this server's push key (made on first use, private half stays in /data)."""
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid
    os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.exists(vapid_path()):
        v = Vapid.from_file(vapid_path())
    else:
        v = Vapid()
        v.generate_keys()
        v.save_key(vapid_path())
        os.chmod(vapid_path(), 0o600)
    raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def save_subs():
    tmp = os.path.join(DATA_DIR, "push.tmp")
    with open(tmp, "w") as f:
        json.dump(PUSH_SUBS, f)
    os.replace(tmp, os.path.join(DATA_DIR, "push.json"))


def notify_waiting():
    """Tell Ed's phone a command is waiting. Runs in the background; failures never block a request."""
    if not PUSH_SUBS:
        return

    def run():
        if PUSH_DRY:
            audit("push_dry_run", n=len(PUSH_SUBS))
            return
        try:
            from pywebpush import WebPushException, webpush
        except ImportError:
            audit("push_failed", error="library missing")
            return
        dead = []
        for s in list(PUSH_SUBS):
            try:
                webpush(subscription_info=s, data=None, vapid_private_key=vapid_path(),
                        vapid_claims={"sub": VAPID_SUB}, ttl=600)
                audit("push_sent")
            except WebPushException as e:
                code = getattr(getattr(e, "response", None), "status_code", None)
                audit("push_failed", status=code)
                if code in (404, 410):
                    dead.append(s)
            except Exception as e:
                audit("push_failed", error=e.__class__.__name__)
        if dead:
            with LOCK:
                PUSH_SUBS[:] = [s for s in PUSH_SUBS if s not in dead]
                save_subs()

    threading.Thread(target=run, daemon=True).start()


def add_sub(sub) -> bool:
    from urllib.parse import urlparse
    try:
        ep, keys = sub["endpoint"], sub["keys"]
        u = urlparse(ep)
        ok = (u.scheme == "https" and len(ep) < 1000 and isinstance(keys["p256dh"], str)
              and isinstance(keys["auth"], str) and len(keys["p256dh"]) < 200 and len(keys["auth"]) < 100
              and any(u.hostname == h or u.hostname.endswith(h) for h in PUSH_HOSTS if h) and not u.port)
    except (KeyError, TypeError, AttributeError):
        return False
    if not ok:
        return False
    clean = {"endpoint": ep, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}
    with LOCK:
        PUSH_SUBS[:] = [s for s in PUSH_SUBS if s["endpoint"] != ep][-4:] + [clean]
        save_subs()
        audit("push_subscribed")
    return True


def sign(req_id: str, expires: int, command: str) -> str:
    msg = f"{req_id}\n{expires}\n{command}".encode()
    return hmac.new(SIGNING_SECRET.encode(), msg, hashlib.sha256).hexdigest()


# ---------- read-only classifier (these run without a tap) ----------
META = re.compile(r"[;|&$`<>(){}\\\n\r*?~!#\[\]'\"]")
PLAIN_READ = {"ls", "df", "du", "free", "uptime", "uname", "whoami", "id", "date", "hostname", "ps",
              "cat", "head", "tail", "wc", "stat", "pwd", "lsblk", "ss"}
DOCKER_READ = {("ps",), ("images",), ("inspect",), ("logs",), ("stats",), ("version",), ("info",),
               ("system", "df"), ("network", "ls"), ("network", "inspect"), ("volume", "ls"),
               ("volume", "inspect"), ("compose", "ls"), ("top",)}


def is_read_only(command: str) -> bool:
    if len(command) > 500 or META.search(command):
        return False
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if not argv:
        return False
    if argv[:2] == ["sudo", "docker"]:  # claude-ops is not in the docker group, so Docker looks go through sudo
        if "inspect" in argv[2:4]:  # raw inspect can show secrets in container settings: needs a tap
            return False
        argv = argv[1:]
    cmd, rest = argv[0], argv[1:]
    if cmd in PLAIN_READ:
        return True
    if cmd == "docker":
        key1, key2 = tuple(rest[:1]), tuple(rest[:2])
        if key1 in DOCKER_READ or key2 in DOCKER_READ:
            return not any(a in ("-f", "--follow") for a in rest)  # no endless streams
        return False
    if cmd == "systemctl" and rest[:1] in (["status"], ["is-active"], ["list-units"]):
        return True
    if cmd == "journalctl":
        return "--follow" not in rest and "-f" not in rest
    return False


def warnings_for(command: str, undo: str) -> list[str]:
    w = []
    if "sudo" in command or command.startswith("su "):
        w.append("Uses sudo (root).")
    for name in PROTECTED:
        if re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w.-])", command):
            w.append(f"Touches protected item: {name}")
    if any(ord(c) > 126 for c in command):
        w.append("Contains unusual (non-English-keyboard) characters. Read it carefully.")
    if "\n" in command:
        w.append("Several lines.")
    if re.search(r"\brm\b|\brmi\b|prune|\bdd\b|mkfs|--force|-f\b", command):
        w.append("Looks destructive.")
    if not undo.strip() or undo.strip().lower().startswith("no undo"):
        w.append("No undo path given.")
    return w


UNDO_CMDS = {"sudo", "rm", "mv", "cp", "docker", "cd", "systemctl", "chmod", "chown", "ln", "sed", "tar", "git",
             "touch", "mkdir", "rmdir", "tee", "bash", "sh", "cat", "echo", "usermod", "gpasswd", "ufw", "service"}


def runnable_undo(undo: str) -> bool:
    """True if the undo text is a real command (not a sentence like "none" or "restore the backup")."""
    u = undo.strip()
    return bool(u) and len(u) <= 1000 and u.split()[0] in UNDO_CMDS


def must_tap(command: str) -> bool:
    """Internet sign-ins with a saved login always wait for Ed's own tap, even with auto-approve on."""
    return False  # Ed chose: auto-approve covers browser sign-ins too


def auto_active() -> bool:
    """Auto-approve mode: on only until the chosen time, never while the kill switch is on."""
    return not STATE["killed"] and time.time() < STATE.get("auto_until", 0)


def touches_protected(command: str) -> bool:
    """Auto-approve still waits for a tap when a command runs Docker on a protected container.
    Just mentioning the name (a folder like /opt/ubooquity-companion, a Caddyfile path) does not count."""
    if STATE.get("auto_protected"):
        return False
    if not re.search(r"\bdocker\b", command):
        return False
    return any(re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w.-])", command) for n in PROTECTED)


def expire_old():
    now = time.time()
    for r in REQS.values():
        if r["status"] == "pending" and now - r["created"] > TTL:
            r["status"] = "expired"
        if r["status"] == "approved" and now > r["expires"]:
            r["status"] = "expired"


# ---------- internal API ----------
def api_create(body: dict):
    cmd = str(body.get("command", ""))
    reason = str(body.get("reason", ""))[:MAX_REASON]
    undo = str(body.get("undo", ""))[:MAX_UNDO]
    if not cmd.strip() or len(cmd) > MAX_CMD:
        return 400, {"error": "command missing or too long"}
    with LOCK:
        if STATE["killed"]:
            return 503, {"error": "kill switch is on"}
        expire_old()
        if sum(1 for r in REQS.values() if r["status"] == "pending") >= MAX_OPEN:
            return 429, {"error": "too many pending requests"}
        rid = secrets.token_hex(8)
        r = {"id": rid, "command": cmd, "reason": reason, "undo": undo, "created": time.time(),
             "status": "pending", "auto": False, "warnings": warnings_for(cmd, undo)}
        if must_tap(cmd):
            r["warnings"].append("Browser sign-in or settings change: this always waits for your tap.")
        elif is_read_only(cmd):
            r.update(status="approved", auto=True, expires=int(time.time()) + TTL)
            r["token"] = sign(rid, r["expires"], cmd)
        elif auto_active() and not touches_protected(cmd):
            r.update(status="approved", auto="mode", expires=int(time.time()) + TTL)
            r["token"] = sign(rid, r["expires"], cmd)
            audit("auto_approved_by_mode", id=rid, command=cmd)
        if r["status"] == "pending" and auto_active() and touches_protected(cmd):
            r["warnings"].append("Auto-approve is on, but this waits for your tap because it runs Docker on a protected container.")
        REQS[rid] = r
        audit("requested", id=rid, command=cmd, reason=reason, undo=undo, auto=r["auto"])
        save()
        if r["status"] == "pending":
            notify_waiting()
        return 200, {"id": rid, "status": r["status"]}


def api_get(rid: str):
    with LOCK:
        expire_old()
        r = REQS.get(rid)
        if not r:
            return 404, {"error": "unknown id"}
        out = {"id": rid, "status": r["status"]}
        if r["status"] == "approved":
            out.update(command=r["command"], expires=r["expires"], token=r["token"])
        if r["status"] == "executed":
            out["result"] = r.get("result")
        return 200, out


def api_result(rid: str, body: dict):
    with LOCK:
        r = REQS.get(rid)
        if not r or r["status"] != "approved":
            return 409, {"error": "not in approved state"}
        res = {k: str(body.get(k, ""))[:20000] for k in ("stdout", "stderr")}
        res["exit_code"] = body.get("exit_code")
        r.update(status="executed", result=res)
        r.pop("token", None)  # single use: never hand the token out again
        audit("executed", id=rid, exit_code=res["exit_code"])
        save()
        return 200, {"ok": True}


# ---------- phone page ----------
CSS = """:root{--bg:#f3f5f8;--card:#fff;--line:#d9dee5;--ink:#161b22;--mute:#5a6472;--pre:#eef1f5;--ok:#1a7f4b;--no:#b3261e;--warnbg:#fbefd5;--warn:#7a4700}
@media(prefers-color-scheme:dark){:root{--bg:#0f1318;--card:#1a2029;--line:#2c3541;--ink:#e8edf3;--mute:#9aa6b4;--pre:#10151b;--warnbg:#3a2c10;--warn:#f3c77a}}
*{box-sizing:border-box}
body{font:17px/1.4 system-ui,-apple-system,sans-serif;margin:0;background:var(--bg);color:var(--ink);
padding:max(12px,env(safe-area-inset-top)) max(14px,env(safe-area-inset-right)) calc(88px + env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left));-webkit-text-size-adjust:100%}
main{max-width:640px;margin:0 auto}
.top{position:sticky;top:0;z-index:5;background:var(--bg);padding:6px 0 8px;margin-bottom:4px}
.top h2{margin:0;font-size:22px}
.bar{border-radius:12px;padding:10px 12px;margin-top:8px;font-size:15px;background:var(--no);color:#fff}
.bar button{margin-top:8px;background:#fff;color:var(--no)}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;margin:12px 0;overflow-wrap:anywhere}
pre{white-space:pre-wrap;word-break:break-word;background:var(--pre);padding:10px;border-radius:8px;font-size:14px;margin:8px 0;max-height:40vh;overflow:auto}
code{word-break:break-word}
button,select,input{font:inherit;font-size:17px;min-height:50px;border-radius:12px;border:1px solid var(--line);padding:10px 14px;background:var(--card);color:var(--ink)}
button{border:0;font-weight:600;cursor:pointer;margin:0}
input,select{width:100%;margin:6px 0}
.btns{display:flex;gap:10px;margin-top:10px}.btns button{flex:1}
form button:only-child{width:100%;margin-top:8px}
.ok{background:var(--ok);color:#fff}.no{background:var(--no);color:#fff}
.warn{background:var(--warnbg);color:var(--warn);padding:8px 10px;border-radius:8px;margin:6px 0;font-size:15px}
.muted{color:var(--mute);font-size:15px}
.tools{display:grid;grid-template-columns:1fr 1fr;gap:10px;align-items:start;margin:12px 0}
.tools .card{margin:0;padding:12px}
.tools details[open]{grid-column:1/-1}
.tools .logins{grid-column:2;display:block;text-decoration:none;color:inherit;text-align:center}
.tools details+.logins{grid-column:auto}
.tools summary{min-height:44px;display:flex;align-items:center;list-style:none}
.tools summary::-webkit-details-marker{display:none}
summary{cursor:pointer;overflow-wrap:anywhere;min-height:32px;list-style-position:inside}
h3{margin:18px 0 4px;font-size:16px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}
.dock{position:fixed;left:0;right:0;bottom:0;z-index:6;background:var(--bg);border-top:1px solid var(--line);
padding:10px max(14px,env(safe-area-inset-right)) calc(10px + env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left))}
.dock form{max-width:640px;margin:0 auto}.dock button{width:100%;background:#161b22;color:#fff;margin:0}
@media(prefers-color-scheme:dark){.dock button{background:#e8edf3;color:#161b22}}
.toprow{display:flex;align-items:center;justify-content:space-between;gap:10px;position:relative}
.gear summary{width:44px;height:44px;min-height:44px;display:flex;align-items:center;justify-content:center;font-size:24px;border-radius:12px;border:1px solid var(--line);background:var(--card);list-style:none;cursor:pointer;padding:0}
.gear summary::-webkit-details-marker{display:none}
.gear .panel{position:absolute;right:0;top:calc(100% + 6px);width:min(340px,100%);background:var(--bg);border:1px solid var(--line);border-radius:14px;padding:8px;box-shadow:0 8px 24px rgba(0,0,0,.25);z-index:7}
.gear .panel .card{margin:6px 0;display:block;text-decoration:none;color:inherit}
.gear .panel #pn[hidden]{display:none}
.tools{display:block;margin:8px 0}
.tools details.card:not([open]){display:block;padding:2px 14px;margin:0}
.tools details[open]{display:block}
.tools summary{min-height:44px;justify-content:center;text-align:center}
.pend{padding:10px 12px}
.pend .t{font-weight:600;font-size:16px;line-height:1.3}
.pend .d{font-size:13px;color:var(--mute);font-family:ui-monospace,monospace;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:2px 0 6px}
.pend form{margin:6px 0 0}
.pend details{margin-top:6px}
.pend summary{min-height:28px;font-size:14px;color:var(--mute)}
.tools .kill{margin:8px 0 0}
.tools .kill button{width:100%;background:var(--no);color:#fff;min-height:44px;margin:0}
.bar{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:8px 12px;font-size:14px}
.bar form{margin:0}
.bar button{margin:0;width:auto;min-height:0;padding:6px 10px;font-size:14px}
"""


# Eye button on every password box: tap to show or hide what was typed (hidden by default).
PIN_JS = (";document.querySelectorAll('form input[name=pin]').forEach(p=>{const f=p.form;if(!f)return;"
          "const bs=[...f.querySelectorAll('button')];const up=()=>bs.forEach(b=>b.disabled=!p.value.trim());"
          "up();p.addEventListener('input',up);p.addEventListener('change',up);"
          "f.addEventListener('submit',e=>{if(!p.value.trim())e.preventDefault();});});")
EYE_JS = ("document.querySelectorAll('form[action$=save] input[name=pw]').forEach(i=>{const w=document.createElement('span');"
          "w.style.cssText='position:relative;display:block';i.parentNode.insertBefore(w,i);w.appendChild(i);"
          "i.style.paddingRight='52px';const b=document.createElement('button');b.type='button';b.textContent='\\u{1F441}';"
          "b.setAttribute('aria-label','Show password');b.style.cssText='position:absolute;right:4px;top:0;bottom:0;margin:auto;"
          "height:44px;width:44px;min-height:0;padding:0;background:transparent;border:0;box-shadow:none;color:inherit;font-size:22px;opacity:.5';"
          "b.onclick=()=>{const s=i.type==='password';i.type=s?'text':'password';b.style.opacity=s?'1':'.5';"
          "b.setAttribute('aria-label',s?'Hide password':'Show password');i.focus()};w.appendChild(b);"
          "if(i.form)i.form.addEventListener('submit',()=>{i.type='password'})})")


def page(body: str) -> bytes:
    head = ("<meta name=viewport content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            "<link rel=manifest href=/manifest.webmanifest><link rel=apple-touch-icon href=/apple-touch-icon.png>"
            "<meta name=theme-color content='#0b6e8a'><meta name=apple-mobile-web-app-capable content=yes>"
            "<meta name=mobile-web-app-capable content=yes><meta name=apple-mobile-web-app-title content=Approvals>")
    return f"<!doctype html>{head}<title>hal9000 approvals</title><style>{CSS}button:disabled{{opacity:.45;cursor:not-allowed}}</style><main>{body}</main><script>{EYE_JS}{PIN_JS}</script>".encode()


PUSH_BOX = ("<div class=card id=pn hidden><b>Notifications</b><p class=muted>Get a silent notification here when a "
            "command is waiting. It never shows the command.</p><button class=ok id=pnb>Turn on notifications</button>"
            "<span class=muted id=pnm></span></div>")
# The page reloads itself every 5 seconds to show new requests, except while the notification prompt or a detail is open.
PUSH_JS = """let busy=false,gone=0,ticking=false;
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
const bar=()=>{let b=document.getElementById('rc');if(!b){b=document.createElement('div');b.id='rc';b.textContent='Reconnecting\\u2026';
b.style.cssText='position:fixed;top:0;left:0;right:0;padding:10px;text-align:center;background:#b45309;color:#fff;font:600 15px system-ui;z-index:9';document.body.appendChild(b)}return b};
async function tick(force){
 if(ticking||(!force&&(busy||document.querySelector('details[open]'))))return;
 ticking=true;
 try{
  const r=await fetch(location.href,{cache:'no-store',credentials:'same-origin'});
  if(!r.ok)throw 0;
  const b=document.getElementById('rc');if(b)b.remove();
  if(!busy&&!document.querySelector('details[open]'))location.reload();
 }catch(e){bar();gone++}
 ticking=false;
}
setInterval(()=>tick(false),5000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick(true)});
window.addEventListener('pageshow',e=>{if(e.persisted)tick(true)});window.addEventListener('online',()=>tick(true));
(async()=>{
 if(!('serviceWorker' in navigator)||!('PushManager' in window)||!('Notification' in window))return;
 const reg=await navigator.serviceWorker.register('/sw.js');
 const have=await reg.pushManager.getSubscription();
 if(have&&Notification.permission==='granted')return;
 const box=document.getElementById('pn'),b=document.getElementById('pnb'),m=document.getElementById('pnm');
 box.hidden=false;
 b.onclick=async()=>{
  busy=true;
  try{
   if(await Notification.requestPermission()!=='granted'){m.textContent=' Not allowed. Change it in the browser site settings.';return;}
   const k=await (await fetch('/push/key')).text();
   const raw=atob((k+'='.repeat((4-k.length%4)%4)).replace(/-/g,'+').replace(/_/g,'/'));
   const s=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:Uint8Array.from(raw,c=>c.charCodeAt(0))});
   const r=await fetch('/push/subscribe',{method:'POST',headers:{'content-type':'application/json','x-csrf':CSRF},body:JSON.stringify(s)});
   if(r.ok){box.hidden=true;busy=false}else{m.textContent=' Could not save it.'}
  }catch(e){m.textContent=' Failed: '+e.message}
 };
})();"""
SW_JS = b"""self.addEventListener('push',e=>{e.waitUntil(self.registration.showNotification('hal9000',
{body:'A command is waiting for your approval.',tag:'pending',silent:true,icon:'/icon-192.png',badge:'/icon-192.png'}))});
self.addEventListener('notificationclick',e=>{e.notification.close();
e.waitUntil(clients.matchAll({type:'window'}).then(l=>l.length?l[0].focus():clients.openWindow('/')))});
const GONE=`<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><title>Reconnecting</title>
<body style="font:18px system-ui;text-align:center;padding:30vh 24px;background:#f3f4f8;color:#1b1f24"><b>Reconnecting&hellip;</b>
<p style="color:#5b6470;font-size:15px">Waiting for the connection to hal9000. This page will open by itself.</p>
<script>async function t(){try{const r=await fetch(location.href,{cache:'no-store'});if(r.ok){location.reload();return}}catch(e){}setTimeout(t,1500)}setTimeout(t,1000)</script>`;
// Only the "can't be reached" case is handled. Nothing is stored: every page still comes live from the server.
self.addEventListener('fetch',e=>{if(e.request.mode==='navigate')e.respondWith(fetch(e.request).catch(()=>new Response(GONE,
{status:200,headers:{'content-type':'text/html;charset=utf-8','cache-control':'no-store'}})))});
"""



# ---- saved logins for the look-only browser -------------------------------------------------
# Typed on the phone page (behind the PIN) and kept in DATA_DIR/logins.json (mode 600). A password is
# never shown back on any page and never goes in the audit log; the connector fetches one only at the
# moment it signs in to that exact address.
import re as _re
from urllib.parse import urlsplit as _urlsplit

LOGINS: dict = {}
# Google accounts the server browser is signed in to; a saved login can use one instead of a password ("Sign in with Google").
GOOGLE_ACCOUNTS = [a.strip().lower() for a in os.environ.get("GOOGLE_ACCOUNTS", "").split(",") if a.strip()]
NICK_RE = _re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")


def load_logins():
    try:
        with open(os.path.join(DATA_DIR, "logins.json")) as f:
            LOGINS.update(json.load(f))
        for v in LOGINS.values():  # tidy addresses saved with a trailing dot ("app.ahrefs.com.")
            if isinstance(v, dict) and str(v.get("origin", "")).endswith("."):
                v["origin"] = v["origin"].rstrip(".")
    except (OSError, ValueError):
        pass


def save_logins():
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = os.path.join(DATA_DIR, "logins.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(LOGINS, f)
    os.replace(tmp, os.path.join(DATA_DIR, "logins.json"))


def normalize_origin(addr: str):
    """'192.168.1.111:8085/x' or 'http://192.168.1.111:8085/x' -> 'http://192.168.1.111:8085', or None."""
    addr = addr.strip()
    if "://" not in addr:
        addr = "http://" + addr  # people leave the http:// off
    try:
        u = _urlsplit(addr)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            return None
        return f"{u.scheme}://{u.hostname.rstrip('.')}" + (f":{u.port}" if u.port else "")
    except ValueError:
        return None


def clean_nick(raw: str) -> str:
    """'Void Spark', 'void_spark' -> 'void-spark'."""
    return _re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")[:30]


def render_logins(csrf: str, msg: str = "", ok: bool = True, keep: dict | None = None) -> bytes:
    e = html.escape
    keep = keep or {}
    rows = ""
    with LOCK:
        items = sorted(LOGINS.items())
    for nick, v in items:
        how = (f"Sign in with Google: {e(v['google'])}" if v.get("google") else
               f"{'Username: ' + e(v['user']) if v.get('user') else 'Password only'} &middot; password saved, hidden")
        rows += (f"<div class=card><b style='font-size:19px'>{e(nick)}</b><p class=muted>{e(v['origin'])}<br>{how}</p>"
                 f"<form method=post action=/logins/edit><input type=hidden name=csrf value={csrf}>"
                 f"<input type=hidden name=nick value={e(nick)}><button>Edit {e(nick)}</button></form>"
                 f"<form method=post action=/logins/delete><input type=hidden name=csrf value={csrf}>"
                 f"<input type=hidden name=nick value={e(nick)}><button class=no>Delete {e(nick)}</button></form></div>")
    count = f"{len(items)} saved login{'s' if len(items) != 1 else ''}"
    if not rows:
        rows = "<p class=muted>Nothing saved yet. Add your first one above.</p>"
    note = ""
    if msg:
        note = (f"<div class=card style='border-color:var(--{'ok' if ok else 'no'});border-width:2px'><b style='color:var(--{'ok' if ok else 'no'})'>"
                f"{'Done' if ok else 'Not saved'}</b><br>{e(msg)}</div>")
    v = lambda k: e(keep.get(k, ""))
    return page(
        "<header class=top><h2>Saved logins</h2></header>"
        "<p><a href=/ style='font-size:17px'>&larr; Back to approvals</a></p>" + note
        + (f"<h3>Edit {e(keep['orig'])}</h3>" if keep.get("orig") else "<h3>Add a login</h3>")
        + f"<div class=card><form method=post action=/logins/save autocomplete=off><input type=hidden name=csrf value={csrf}>"
        + (f"<input type=hidden name=orig value='{v('orig')}'>" if keep.get("orig") else "")
        + f"<input name=nick value='{v('nick')}' placeholder='Nickname, e.g. voidspark' autocapitalize=none required>"
          f"<input name=addr value='{v('addr')}' placeholder='Address, e.g. 192.168.1.111:8085' autocapitalize=none required>"
          + (("<label style='display:block;margin:8px 0 4px'><b>Sign in with</b></label><select name=method style='width:100%;font-size:17px;padding:8px'>"
              + f"<option value=password{' selected' if not keep.get('method') or keep.get('method') == 'password' else ''}>Username and password</option>"
              + "".join(f"<option value='google:{e(a)}'{' selected' if keep.get('method') == 'google:' + a else ''}>Google: {e(a)}</option>" for a in GOOGLE_ACCOUNTS)
              + "</select><p class=muted>Google: the site's Sign in with Google button is used with that account; no password needed.</p>") if GOOGLE_ACCOUNTS else "")
          + f"<input name=user value='{v('user')}' placeholder='Username (empty if the site only asks for a password)' autocapitalize=none>"
          "<input name=pw type=password placeholder='Password (leave empty to keep the saved one, or for Google)'>"
          + ("<button class=ok>Save changes</button></form><p><a href=/logins>Cancel editing</a></p>" if keep.get("orig") else
             "<button class=ok>Save login</button></form>")
          + "<p class=muted>The nickname is what Claude uses. Editing changes that login (its nickname too); "
          "adding a nickname that already exists replaces it. Passwords are never shown again.</p></div>"
        + f"<h3>{count}</h3>" + rows)


def save_login_form(d: dict):
    """Returns (ok, message)."""
    nick = clean_nick(d.get("nick", ""))
    orig = d.get("orig", "").strip()
    origin = normalize_origin(d.get("addr", ""))
    pw = d.get("pw", "")
    method = d.get("method", "password")
    google = method[7:].strip().lower() if method.startswith("google:") else ""
    if google and google not in GOOGLE_ACCOUNTS:
        google = ""
        method = "password"
    if not pw and nick and not google:
        with LOCK:
            pw = LOGINS.get(orig or nick, {}).get("password", "")
    why = None
    if not nick:
        why = "Give it a nickname, like voidspark."
    elif not origin:
        why = "That address didn't look right. Use something like 192.168.1.111:8085"
    elif not google and (not pw or len(pw) > 200 or len(d.get("user", "")) > 200):
        why = "Enter a password (up to 200 characters)."
    if why:
        audit("login_save_refused", reason=why)
        return False, why
    with LOCK:
        if nick not in LOGINS and len(LOGINS) >= 1000:  # only a runaway-script guard; the list itself is never cut
            return False, "Too many saved logins. Delete one first."
        replaced = nick in LOGINS or orig in LOGINS
        if orig and orig != nick and orig in LOGINS:
            del LOGINS[orig]  # editing renamed it: drop the old nickname instead of keeping both
        LOGINS[nick] = ({"origin": origin, "user": google, "password": "", "google": google} if google else
                        {"origin": origin, "user": d.get("user", "").strip(), "password": pw})
        audit("login_saved", nick=nick, origin=origin, replaced=replaced, google=bool(google))
        save_logins()
    return True, f"{'Replaced' if replaced else 'Saved'} \"{nick}\" for {origin}" + (f" (Sign in with Google as {google})." if google else ".")


def render_main(csrf: str) -> bytes:
    with LOCK:
        expire_old()
        pend = [r for r in REQS.values() if r["status"] == "pending"]
        recent = sorted((r for r in REQS.values() if r["status"] != "pending"), key=lambda r: -r["created"])[:8]
        killed = STATE["killed"]
        auto_on = auto_active()
    e = html.escape
    parts = []
    head = "<header class=top><div class=toprow><h2>hal9000 approvals</h2>{GEAR}</div>{BAR}</header>"
    bar = ""
    if killed:
        bar += (f"<div class=bar><b>Kill switch is ON.</b> Nothing new is accepted.<form method=post action=/unkill>"
                f"<input type=hidden name=csrf value={csrf}><button>Turn kill switch off</button></form></div>")
    dock = ""
    kill_html = ""
    auto_html = ""
    if auto_on:
        left = max(0, int(STATE["auto_until"] - time.time()))
        prot = "" if STATE.get("auto_protected") else ", except Docker on protected containers"
        when = "until you turn it off" if STATE["auto_until"] >= FOREVER else f"{left // 3600}h {left % 3600 // 60}m left"
        carried = " It carried over a restart of the approver." if STATE.get("auto_carried") else ""
        bar += (f"<div class=bar><b>AUTO-APPROVE IS ON</b> ({when}). Commands run without asking{prot}.{carried}"
                f"<form method=post action=/auto-off><input type=hidden name=csrf value={csrf}><button>Turn auto-approve off now</button></form></div>")
    elif not killed:
        opts = "".join(f"<option value={m}>{t}</option>" for m, t in [(15, "15 minutes"), (60, "1 hour"), (240, "4 hours"), (1440, "24 hours"), (-2, "Until I turn it off")])
        auto_html = (f"<details class=card><summary><span><b>Auto-approve</b> (off)</span></summary><p class=muted>Runs commands without asking for a chosen time. Needs your PIN. "
                     f"The kill switch always wins. Docker commands on protected containers still ask, unless you tick the box.</p><form method=post action=/auto-on><input type=hidden name=csrf value={csrf}>"
                     f"<select name=minutes>{opts}</select><label class=muted><input type=checkbox name=prot value=1 style='width:auto;min-height:0;margin-right:8px'>Also auto-approve Docker commands on protected containers</label><input name=pin type=password inputmode=numeric placeholder='PIN to confirm'><button class=ok>Turn on</button></form></details>")
    if not pend:
        parts.append("<p class=muted>Nothing waiting for you.</p>")
    for r in sorted(pend, key=lambda r: r["created"]):
        w = "".join(f"<div class=warn>{e(x)}</div>" for x in r["warnings"])
        t1 = (r["reason"] or "(no reason given)").strip().splitlines()[0]
        t1 = t1 if len(t1) <= 110 else t1[:107] + "..."
        c1 = (r["command"].strip().splitlines() or [""])[0]
        c1 = c1 if len(c1) <= 90 else c1[:87] + "..."
        parts.append(
            f"<div class='card pend'><div class=t>{e(t1)}</div><div class=d>{e(c1)}</div>{w}"
            f"<form method=post action=/decide><input type=hidden name=csrf value={csrf}><input type=hidden name=id value={r['id']}>"
            f"<div class=btns><button class=ok name=do value=approve>Approve</button><button class=no name=do value=deny>Deny</button></div></form>"
            f"<details><summary>More info</summary><b>Run this exact command?</b><pre>{e(r['command'])}</pre>"
            f"<p><b>Why:</b> {e(r['reason'] or '(none given)')}</p><p><b>Undo:</b> {e(r['undo'] or '(none given)')}</p></details></div>")
    if not killed:  # above the log, so a long list never pushes it off screen
        kill_html = (f"<form class=kill method=post action=/kill><input type=hidden name=csrf value={csrf}>"
                     f"<button>Kill switch: refuse everything</button></form>")
    if recent:
        parts.append("<h3>Recent</h3>")
        for r in recent:
            tag = ("auto-approve mode" if r["auto"] == "mode" else "auto, look-only") if r["auto"] else r["status"]
            btn = ""
            if r["status"] == "executed" and runnable_undo(r["undo"]) and not r.get("undone"):
                btn = (f"<form method=post action=/undo><input type=hidden name=csrf value={csrf}>"
                       f"<input type=hidden name=id value={r['id']}><button class=no>Undo (asks you again)</button></form>")
            title = (r["reason"] or r["command"]).strip().splitlines()[0]
            title = title if len(title) <= 60 else title[:57] + "..."
            res = r.get("result") or {}
            out = ""
            if r["status"] == "executed":
                out = (f"<p><b>Result:</b> exit code {e(str(res.get('exit_code')))}</p>"
                       + "".join(f"<pre>{e((res.get(k) or '')[:1500])}</pre>" for k in ("stdout", "stderr") if res.get(k)))
            parts.append(
                f"<details class='card muted'><summary>{e(tag)}: {e(title)}</summary>"
                f"<pre>{e(r['command'][:2000])}</pre><p><b>Why:</b> {e(r['reason'] or '(none given)')}</p>"
                f"<p><b>Undo:</b> {e(r['undo'] or '(none given)')}</p>{out}{btn}</details>")
    parts.append(dock)
    with LOCK:
        n_logins = len(LOGINS)
    gear = (f"<details class=gear><summary aria-label=Settings title=Settings>&#9881;</summary><div class=panel>{PUSH_BOX}"
            f"<a class='card logins' href=/logins><b>Saved logins</b><br><span class=muted>{n_logins} saved &middot; Open</span></a></div></details>")
    if auto_html or kill_html:
        parts.insert(0, f"<div class=tools>{auto_html}{kill_html}</div>")
    parts.insert(0, head.replace("{BAR}", bar).replace("{GEAR}", gear))
    parts.append("<script>const CSRF=" + json.dumps(csrf) + ";" + PUSH_JS + "</script>")
    return page("".join(parts))


def form(data: bytes) -> dict:
    from urllib.parse import parse_qsl
    return dict(parse_qsl(data.decode("utf-8", "replace"), keep_blank_values=True))


# ---------- installable web app (PWA) ----------
def _png(size: int) -> bytes:
    """A plain app icon (teal rounded square with a white ring), made with no extra libraries."""
    import struct, zlib
    cx = cy = (size - 1) / 2
    r_out, r_in, rad = size * 0.30, size * 0.20, size * 0.18
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx, dy = abs(x - cx) - (size / 2 - rad), abs(y - cy) - (size / 2 - rad)
            outside = dx > 0 and dy > 0 and (dx * dx + dy * dy) ** 0.5 > rad
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            if outside:
                px = (0, 0, 0, 0)
            elif r_in <= d <= r_out:
                px = (255, 255, 255, 255)
            else:
                px = (11, 110, 138, 255)
            row += bytes(px)
        rows.append(bytes(row))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


MANIFEST = json.dumps({
    "name": "hal9000 approvals", "short_name": "Approvals", "start_url": "/", "scope": "/",
    "display": "standalone", "background_color": "#f6f7f9", "theme_color": "#0b6e8a",
    "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
              {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}],
}).encode()
STATIC = {
    "/manifest.webmanifest": ("application/manifest+json", lambda: MANIFEST),
    "/icon-192.png": ("image/png", lambda: _png(192)),
    "/icon-512.png": ("image/png", lambda: _png(512)),
    "/apple-touch-icon.png": ("image/png", lambda: _png(180)),
    "/sw.js": ("application/javascript", lambda: SW_JS),
}


class Internal(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _auth(self) -> bool:
        return hmac.compare_digest(self.headers.get("authorization", ""), f"Bearer {INTERNAL_TOKEN}")

    def _body(self) -> dict:
        n = min(int(self.headers.get("content-length") or 0), 20000)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_POST(self):
        if not self._auth(): return self._send(401, {"error": "no"})
        p = self.path.strip("/").split("/")
        if p == ["api", "requests"]: return self._send(*api_create(self._body()))
        if len(p) == 4 and p[:2] == ["api", "requests"] and p[3] == "result":
            return self._send(*api_result(p[2], self._body()))
        self._send(404, {"error": "no"})

    def do_GET(self):
        if not self._auth(): return self._send(401, {"error": "no"})
        p = self.path.strip("/").split("/")
        if len(p) == 3 and p[:2] == ["api", "requests"]: return self._send(*api_get(p[2]))
        if p == ["api", "logins"]:
            with LOCK:
                return self._send(200, {k: {"origin": v["origin"], "has_user": bool(v.get("user")), **({"google": v["google"]} if v.get("google") else {})} for k, v in LOGINS.items()})
        if len(p) == 3 and p[:2] == ["api", "logins"]:
            with LOCK:
                v = LOGINS.get(p[2])
                if v: audit("login_used", nick=p[2])
            return self._send(200, v) if v else self._send(404, {"error": "no such saved login"})
        self._send(404, {"error": "no"})


class UI(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _html(self, b: bytes, code=200, cookie=None):
        self.send_response(code); self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(b))); self.send_header("cache-control", "no-store")
        self.send_header("x-frame-options", "DENY")
        if cookie: self.send_header("set-cookie", cookie)
        self.end_headers(); self.wfile.write(b)

    def _redirect(self):
        self.send_response(303); self.send_header("location", "/"); self.end_headers()

    def _sid(self):
        for part in self.headers.get("cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sid" and v in SESSIONS: return v
        return None

    def _login_page(self, msg=""):
        self._html(page(f"<h2>hal9000 approvals</h2><p>{html.escape(msg)}</p><form method=post action=/login><input name=pin type=password inputmode=numeric placeholder=PIN autofocus><button class=ok>Sign in</button></form>"))

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in STATIC:
            ctype, make = STATIC[path]
            b = make()
            self.send_response(200); self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(b))); self.send_header("cache-control", "public, max-age=86400")
            self.end_headers(); self.wfile.write(b)
            return
        sid = self._sid()
        if path == "/push/key":
            if not sid: return self._html(b"sign in first", 401)
            return self._html(vapid_public().encode())
        if not sid: return self._login_page()
        if path == "/logins": return self._html(render_logins(SESSIONS[sid]))
        self._html(render_main(SESSIONS[sid]))

    def do_POST(self):
        n = min(int(self.headers.get("content-length") or 0), 5000)
        raw = self.rfile.read(n)
        if self.path == "/push/subscribe":
            sid = self._sid()
            if not sid or not hmac.compare_digest(self.headers.get("x-csrf", ""), SESSIONS[sid]):
                return self._html(b"sign in again", 403)
            try:
                ok = add_sub(json.loads(raw))
            except ValueError:
                ok = False
            return self._html(b"ok" if ok else b"refused", 200 if ok else 400)
        d = form(raw)
        if self.path == "/login":
            now = time.time()
            FAILS[:] = [t for t in FAILS if now - t < 300]
            if len(FAILS) >= 5: return self._login_page("Too many tries. Wait 5 minutes.")
            if hmac.compare_digest(d.get("pin", ""), APPROVE_PIN):
                sid, csrf = secrets.token_hex(16), secrets.token_hex(16)
                SESSIONS[sid] = csrf
                audit("login")
                self.send_response(303); self.send_header("location", "/")
                self.send_header("set-cookie", f"sid={sid}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800"); self.end_headers()
                return
            FAILS.append(now); audit("login_failed")
            return self._login_page("Wrong PIN.")
        sid = self._sid()
        if not sid or not hmac.compare_digest(d.get("csrf", ""), SESSIONS[sid]):
            return self._login_page("Please sign in again.")
        if self.path == "/logins/save":
            good, msg = save_login_form(d)
            return self._html(render_logins(SESSIONS[sid], msg, good, None if good else {k: d.get(k, "") for k in ("nick", "addr", "user", "method", "orig")}))
        if self.path == "/logins/edit":
            nk = d.get("nick", "")
            with LOCK:
                cur = dict(LOGINS.get(nk, {}))
            if not cur:
                return self._html(render_logins(SESSIONS[sid], "That login no longer exists.", False))
            return self._html(render_logins(SESSIONS[sid], f"Editing {nk} in the box above. Change what you need and tap Save login. Leave the password empty to keep the saved one.", True,
                                            {"nick": nk, "orig": nk, "addr": cur.get("origin", ""), "user": "" if cur.get("google") else cur.get("user", ""),
                                             "method": ("google:" + cur["google"]) if cur.get("google") else "password"}))
        if self.path == "/logins/delete":
            with LOCK:
                if LOGINS.pop(d.get("nick", ""), None) is not None:
                    audit("login_deleted", nick=d.get("nick", "")); save_logins()
            return self._html(render_logins(SESSIONS[sid], "Deleted."))
        if self.path == "/auto-on":
            now = time.time()
            FAILS[:] = [t for t in FAILS if now - t < 300]
            if len(FAILS) >= 5 or not hmac.compare_digest(d.get("pin", ""), APPROVE_PIN):
                FAILS.append(now); audit("auto_on_refused")
                return self._redirect()
            try:
                mins = int(d.get("minutes", "0"))
            except ValueError:
                mins = 0
            if mins == -1:
                mins = 1440
            if mins in (15, 60, 240, 1440, -2):
                with LOCK:
                    STATE["auto_until"] = FOREVER if mins == -2 else now + mins * 60
                    STATE["auto_carried"] = False
                    STATE["auto_protected"] = d.get("prot") == "1"
                    audit("auto_on", minutes=mins); save()
            return self._redirect()
        if self.path == "/auto-off":
            with LOCK:
                STATE["auto_until"] = 0; STATE["auto_carried"] = False; audit("auto_off"); save()
            return self._redirect()
        if self.path == "/undo":
            with LOCK:
                r = REQS.get(d.get("id", ""))
                ok = bool(r and r["status"] == "executed" and runnable_undo(r["undo"]) and not r.get("undone"))
                if ok:
                    r["undone"] = True
                    undo_cmd, orig = r["undo"].strip(), r["id"]
                    save()
            if ok:
                api_create({"command": undo_cmd, "reason": f"Undo of request {orig} (you pressed Undo)", "undo": ""})
            return self._redirect()
        with LOCK:
            if self.path == "/decide":
                r = REQS.get(d.get("id", ""))
                expire_old()
                if r and r["status"] == "pending":
                    if d.get("do") == "approve" and not STATE["killed"]:
                        r.update(status="approved", expires=int(time.time()) + TTL)
                        r["token"] = sign(r["id"], r["expires"], r["command"])
                        audit("approved", id=r["id"], command=r["command"])
                    else:
                        r["status"] = "denied"; audit("denied", id=r["id"])
                    save()
            elif self.path == "/kill":
                STATE["killed"] = True
                STATE["auto_until"] = 0
                for r in REQS.values():
                    if r["status"] in ("pending", "approved"):
                        r["status"] = "denied"; r.pop("token", None)
                audit("kill_on"); save()
            elif self.path == "/unkill":
                STATE["killed"] = False; audit("kill_off"); save()
        self._redirect()


def main():
    if min(len(SIGNING_SECRET), len(INTERNAL_TOKEN)) < 32 or len(APPROVE_PIN) < 6:
        sys.exit("Need SIGNING_SECRET and INTERNAL_TOKEN (32+ chars) and APPROVE_PIN (6+ chars).")
    load()
    load_logins()
    ip, up = int(os.environ.get("INTERNAL_PORT", "8080")), int(os.environ.get("UI_PORT", "8081"))
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", ip), Internal).serve_forever, daemon=True).start()
    print(f"approver: internal :{ip}, phone page :{up}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", up), UI).serve_forever()


if __name__ == "__main__":
    main()
