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
    check("save works", "Saved &quot;voidspark&quot;" in save(nick="Voidspark", addr="http://192.168.1.111:8085/some/page", user="ed", pw=PW))
    check("nickname with spaces/underscores is tidied", "gamebook-reader" in save(nick="Gamebook_Reader ", addr="192.168.1.111:8086", user="", pw="x2"))
    check("address without http:// is accepted", "http://192.168.1.111:8086" in ui.get("/logins").text)
    check("third login accepted too", "Saved &quot;third&quot;" in save(nick="third", addr="http://192.168.1.50:3000", user="a", pw="x3"))
    page3 = ui.get("/logins").text
    check("all three listed and counted", "3 saved logins" in page3 and all(n in page3 for n in ("voidspark", "gamebook-reader", "third")))
    check("main page has a Saved logins button with the count", "3 saved" in ui.get("/").text and "href=/logins" in ui.get("/").text)
    bad = save(nick="x", addr="ftp://a", user="keepme", pw="x")
    check("bad address refused and typed values kept", "Not saved" in bad and "keepme" in bad and "x" not in bad.split("name=pw")[1][:30].replace("password", ""))
    check("address with embedded login refused", "Not saved" in save(nick="x", addr="http://u:p@a:1", user="", pw="x"))
    check("empty password refused", "Not saved" in save(nick="x", addr="http://a:1", user="", pw=""))
    check("no csrf refused", "sign in again" in ui.post("/logins/save", data={"nick": "x", "addr": "http://a:1", "pw": "x"}).text.lower())
    lst = api.get("/api/logins").json()
    check("list has origin only, no password", set(lst) == {"voidspark", "gamebook-reader", "third"} and "password" not in json.dumps(lst))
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
    for i in range(12):
        save(nick=f"site{i}", addr=f"192.168.1.{i + 10}:80{i:02d}", user="", pw="x")
    many = api.get("/api/logins").json()
    pg = ui.get("/logins").text
    check("15 logins: all in the API, none cut", len(many) == 15)
    check("15 logins: all on the page, none cut", "15 saved logins" in pg and all(f"site{i}" in pg for i in range(12)))
    check("15 logins: main page says 15", "15 saved" in ui.get("/").text)
    for i in range(12):
        ui.post("/logins/delete", data={"csrf": csrf, "nick": f"site{i}"})
    ui.post("/logins/delete", data={"csrf": csrf, "nick": "gamebook-reader"})
    ui.post("/logins/delete", data={"csrf": csrf, "nick": "third"})
    check("delete works", api.get("/api/logins").json() == {})
finally:
    srv.terminate()
sys.exit(0 if ok else 1)
