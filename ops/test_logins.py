"""Local test of the Saved logins page and its connector API (no Docker, nothing on a server).
Run:  python test_logins.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp()
TOK, PIN, PW = "t" * 40, "123456", "p@ss w0rd&=+"
env = {**os.environ, "SIGNING_SECRET": "s" * 40, "INTERNAL_TOKEN": TOK, "APPROVE_PIN": PIN, "DATA_DIR": os.path.join(tmp, "data"),
       "INTERNAL_PORT": "18090", "UI_PORT": "18091", "NO_PROXY": "127.0.0.1"}
srv = subprocess.Popen([sys.executable, os.path.join(HERE, "approver", "server.py")], env=env)
time.sleep(1.5)
api = httpx.Client(base_url="http://127.0.0.1:18090", headers={"authorization": f"Bearer {TOK}"}, trust_env=False)
ui = httpx.Client(base_url="http://127.0.0.1:18091", follow_redirects=True, trust_env=False)
ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


try:
    check("page needs sign-in", "PIN" in ui.get("/logins").text)
    ui.post("/login", data={"pin": PIN})
    csrf = re.search(r"name=csrf value=([a-f0-9]+)", ui.get("/logins").text).group(1)
    save = lambda **kw: ui.post("/logins/save", data={"csrf": csrf, **kw}).text
    check("save works", "Saved voidspark" in save(nick="Voidspark", addr="http://192.168.1.111:8085/some/page", user="ed", pw=PW))
    check("bad nickname refused", "Nickname" in save(nick="bad name!", addr="http://a:1", user="", pw="x"))
    check("bad address refused", "Address" in save(nick="x", addr="ftp://a", user="", pw="x"))
    check("address with embedded login refused", "Address" in save(nick="x", addr="http://u:p@a:1", user="", pw="x"))
    check("empty password refused", "password" in save(nick="x", addr="http://a:1", user="", pw="").lower())
    check("no csrf refused", "sign in again" in ui.post("/logins/save", data={"nick": "x", "addr": "http://a:1", "pw": "x"}).text.lower())
    lst = api.get("/api/logins").json()
    check("list has origin only, no password", lst == {"voidspark": {"origin": "http://192.168.1.111:8085", "has_user": True}})
    full = api.get("/api/logins/voidspark").json()
    check("connector gets the secret", full["password"] == PW and full["user"] == "ed")
    check("unknown nickname is 404", api.get("/api/logins/nope").status_code == 404)
    check("api needs the token", httpx.get("http://127.0.0.1:18090/api/logins", trust_env=False).status_code == 401)
    page = ui.get("/logins").text
    check("password never shown on the page", PW not in page and "p@ss" not in page)
    audit = open(os.path.join(tmp, "data", "audit.jsonl")).read()
    check("password never in the audit log", PW not in audit and "login_saved" in audit and "login_used" in audit)
    mode = os.stat(os.path.join(tmp, "data", "logins.json")).st_mode & 0o777
    check("file is private (600)", mode == 0o600)
    ui.post("/logins/delete", data={"csrf": csrf, "nick": "voidspark"})
    check("delete works", api.get("/api/logins").json() == {})
finally:
    srv.terminate()
sys.exit(0 if ok else 1)
