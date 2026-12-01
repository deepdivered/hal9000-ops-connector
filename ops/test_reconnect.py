"""The phone page shows 'Reconnecting...' instead of the browser error, and caches nothing.
Run:  python test_reconnect.py   (real approver on ports 18390/18391)
"""
import os, re, subprocess, sys, tempfile, time
import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
PIN = "123456"
env = {**os.environ, "SIGNING_SECRET": "s" * 40, "INTERNAL_TOKEN": "t" * 40, "APPROVE_PIN": PIN, "DATA_DIR": tempfile.mkdtemp(),
       "PUSH_DRY_RUN": "1", "INTERNAL_PORT": "18390", "UI_PORT": "18391"}
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)

p = subprocess.Popen([sys.executable, os.path.join(HERE, "approver", "server.py")], env=env)
time.sleep(1.5)
try:
    ui = httpx.Client(base_url="http://127.0.0.1:18391", follow_redirects=True)
    sw = ui.get("/sw.js")   # no sign-in needed: it has nothing private in it
    check("service worker is served without sign-in", sw.status_code == 200 and "javascript" in sw.headers["content-type"])
    check("service worker shows a Reconnecting page when the server can't be reached", "Reconnecting" in sw.text and "'navigate'" in sw.text)
    check("service worker stores nothing (no cache API)", not re.search(r"caches\.|cache\.put|\.addAll|indexedDB", sw.text))
    check("the offline page has no private data", "csrf" not in sw.text.lower() and "pin" not in sw.text.lower().replace("pinned", ""))
    page = ui.post("/login", data={"pin": PIN}).text
    check("main page re-checks when the app comes back into view", "visibilitychange" in page and "Reconnecting" in page)
    check("main page registers the service worker for everyone", "register('/sw.js')" in page)
    check("page no longer blindly reloads into a browser error", "setInterval(()=>location.reload()" not in page and "cache:'no-store'" in page)
finally:
    p.terminate()
print("ALL PASSED" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
