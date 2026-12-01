"""Browser sign-in test against a fake site that behaves like Voidspark (a bare 401 "Password required").
Needs a headless Chrome. Set CHROME=/path/to/chrome-headless-shell (or it looks in the usual places); skipped if none.
Run:  python test_basic_auth.py
"""
import asyncio
import base64
import glob
import http.server
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PW = "s3cret-Pass"


def outbound_ip() -> str:
    """An address that is not loopback (the browser module always refuses 127.x)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    finally:
        s.close()


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        a = self.headers.get("authorization", "")
        pw = base64.b64decode(a.split()[1]).decode().partition(":")[2] if a.startswith("Basic ") else ""
        if self.path.startswith(("/pwonly", "/nochallenge")) and pw == PW:
            body, code, ctype, challenge = b"<h1>HOME</h1>", 200, "text/html", False
        else:
            body, code, ctype = b"Password required", 401, "text/plain"
            challenge = not self.path.startswith("/nochallenge")
        self.send_response(code)
        self.send_header("content-type", ctype)
        if code == 401 and challenge:
            self.send_header("WWW-Authenticate", 'Basic realm="x"')
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def find_chrome():
    for c in [os.environ.get("CHROME", "")] + glob.glob("/opt/pw-browsers/chromium_headless_shell-*/*/chrome-headless-shell"):
        if c and os.path.exists(c):
            return c


chrome = find_chrome()
if not chrome:
    print("SKIP no headless Chrome found (set CHROME=...)")
    sys.exit(0)

ip = outbound_ip()
srv = http.server.ThreadingHTTPServer((ip, 0), Site)
threading.Thread(target=srv.serve_forever, daemon=True).start()
origin = f"http://{ip}:{srv.server_address[1]}"
proc = subprocess.Popen([chrome, "--no-sandbox", "--remote-debugging-port=19222", f"--user-data-dir={tempfile.mkdtemp()}"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
os.environ["BROWSER_CDP"] = "http://127.0.0.1:19222"
os.environ["NO_PROXY"] = "127.0.0.1," + ip
time.sleep(2)
import browser  # noqa: E402

ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


async def look(path, pw, user=""):
    login = {"origin": origin, "user": user, "password": pw}
    info, _ = await browser.run(origin + path, "report", login=login, wait=0.5)
    return info


async def main():
    i = await look("/pwonly", PW)
    check("password-only basic auth with a challenge signs in", i["http_status"] == 200 and "signed in" in i["login"])
    i = await look("/pwonly", "wrong")
    check("wrong password says so", i["http_status"] == 401 and "refused the saved" in i["login"])
    i = await look("/nochallenge", PW)
    check("401 without a challenge: saved login is sent up front", i["http_status"] == 200 and "up front" in i["login"])
    i = await look("/nochallenge", "wrong")
    check("401 without a challenge and wrong password says so", i["http_status"] == 401 and "refused" in i["login"])
    # the login must never go to another address
    other = {"origin": "http://192.0.2.77:9", "user": "", "password": PW}
    info, _ = await browser.run(origin + "/nochallenge", "report", login=other, wait=0.5)
    check("a saved login is not sent to a different address", info["http_status"] == 401)


try:
    asyncio.run(main())
finally:
    proc.terminate()
    srv.shutdown()
sys.exit(0 if ok else 1)
