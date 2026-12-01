"""Local test of the approval service and host runner (no Docker, no SSH, nothing on a server).
Run:  python test_approval.py
"""
import html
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
SECRET, TOK, PIN = "s" * 40, "t" * 40, "123456"
conf, state = os.path.join(tmp, "conf"), os.path.join(tmp, "state")
os.makedirs(conf)
open(os.path.join(conf, "secret"), "w").write(SECRET)
env = {**os.environ, "SIGNING_SECRET": SECRET, "INTERNAL_TOKEN": TOK, "APPROVE_PIN": PIN,
       "DATA_DIR": os.path.join(tmp, "data"), "PUSH_DRY_RUN": "1", "INTERNAL_PORT": "18080", "UI_PORT": "18081"}
srv = subprocess.Popen([sys.executable, os.path.join(HERE, "approver", "server.py")], env=env)
time.sleep(1.5)
api = httpx.Client(base_url="http://127.0.0.1:18080", headers={"authorization": f"Bearer {TOK}"})
ui = httpx.Client(base_url="http://127.0.0.1:18081", follow_redirects=True)
renv = {**os.environ, "CLAUDE_OPS_CONF": conf, "CLAUDE_OPS_STATE": state, "CLAUDE_OPS_LOG": os.path.join(tmp, "runner.jsonl"), "CLAUDE_OPS_RUN_AS": ""}
ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


def runner(req):
    p = subprocess.run([sys.executable, os.path.join(HERE, "runner", "claude-ops-run")], input=json.dumps(req).encode(), capture_output=True, env=renv)
    return json.loads(p.stdout or b"{}")


def login():
    r = ui.post("/login", data={"pin": PIN})
    return re.search(r"name=csrf value=(\w+)", r.text).group(1)


try:
    # 1. look-only command is auto-approved and runs
    r = api.post("/api/requests", json={"command": "echo", "reason": "t", "undo": ""}).json()
    check("plain 'echo' is NOT in the look-only list (needs a tap)", r["status"] == "pending")
    r = api.post("/api/requests", json={"command": "ls /tmp", "reason": "t", "undo": ""}).json()
    check("'ls /tmp' is auto-approved", r["status"] == "approved")
    g = api.get(f"/api/requests/{r['id']}").json()
    out = runner(g)
    check("runner runs the auto-approved command", out.get("exit_code") == 0)
    check("same approval cannot be replayed", "already used" in runner(g).get("refused", ""))

    # 2. things that must NOT be auto-approved
    for c in ["ls /tmp; rm -rf x", "cat /etc/passwd | sh", "sudo ls", "docker rm -f caddy", "docker run alpine", "ls $(whoami)", "find / -delete", "docker logs -f web", "ls\nrm x"]:
        s = api.post("/api/requests", json={"command": c, "reason": "t", "undo": ""}).json()["status"]
        check(f"needs a tap: {c!r}", s == "pending")

    sys.path.insert(0, os.path.join(HERE, "approver"))
    from server import is_read_only  # classifier only; no server side effects on import
    for c, want in [("sudo docker ps", True), ("sudo docker logs --tail 20 caddy", True), ("sudo docker inspect caddy", False),
                    ("sudo docker network inspect bridge", False), ("sudo docker rm -f caddy", False),
                    ("sudo docker compose up -d", False), ("sudo -u root docker ps", False), ("sudo ls", False),
                    ("sudo docker logs -f web", False)]:
        check(f"classifier: {c!r} look-only={want}", is_read_only(c) == want)

    # 3. approve a change on the phone page, then run
    marker = os.path.join(tmp, "marker")
    cmd = f"touch {marker} && echo done"
    rid = api.post("/api/requests", json={"command": cmd, "reason": "make a marker", "undo": f"rm {marker}"}).json()["id"]
    check("pending shows nothing runnable", api.get(f"/api/requests/{rid}").json() == {"id": rid, "status": "pending"})
    check("phone page needs the PIN", "PIN" in ui.get("/").text)
    check("wrong PIN rejected", "Wrong PIN" in ui.post("/login", data={"pin": "000000"}).text)
    csrf = login()
    page = ui.get("/").text
    check("page shows the exact command and the undo", html.escape(cmd) in page and f"rm {marker}" in page)
    ui.post("/decide", data={"csrf": "bad", "id": rid, "do": "approve"})
    check("approve without the CSRF token is refused", api.get(f"/api/requests/{rid}").json()["status"] == "pending")
    ui.post("/decide", data={"csrf": csrf, "id": rid, "do": "approve"})
    g = api.get(f"/api/requests/{rid}").json()
    check("approved after the tap", g["status"] == "approved")
    check("tampered command is refused by the runner", "signature" in runner({**g, "command": g["command"] + " ; id"}).get("refused", ""))
    check("wrong token is refused", "signature" in runner({**g, "token": "0" * 64}).get("refused", ""))
    out = runner(g)
    check("exact approved command runs", out.get("exit_code") == 0 and os.path.exists(marker) and "done" in out["stdout"])
    api.post(f"/api/requests/{rid}/result", json=out)
    check("token is not handed out again after the result", "token" not in api.get(f"/api/requests/{rid}").json())

    # 4. expiry
    old = {**g, "id": "abc123", "expires": int(time.time()) - 5}
    import hashlib, hmac
    old["token"] = hmac.new(SECRET.encode(), f"abc123\n{old['expires']}\n{old['command']}".encode(), hashlib.sha256).hexdigest()
    check("expired approval refused", "expired" in runner(old).get("refused", ""))

    # 5. warnings
    rid = api.post("/api/requests", json={"command": "sudo docker restart caddy", "reason": "t", "undo": "no undo possible"}).json()["id"]
    page = ui.get("/").text
    check("warnings for sudo, protected name, no undo", "Uses sudo" in page and "protected item: caddy" in page and "No undo path" in page)
    rid2 = api.post("/api/requests", json={"command": "echo hі", "reason": "t", "undo": "x"}).json()["id"]
    check("warning for odd characters", "unusual" in ui.get("/").text)

    # 5b. installable web app
    m = httpx.get("http://127.0.0.1:18081/manifest.webmanifest")
    check("manifest served without login", m.status_code == 200 and m.json()["display"] == "standalone")
    ic = httpx.get("http://127.0.0.1:18081/icon-192.png")
    check("icon is a real PNG", ic.status_code == 200 and ic.content[:8] == b"\x89PNG\r\n\x1a\n")
    check("page links the manifest", "manifest.webmanifest" in ui.get("/").text)

    # 5c. phone notifications
    sw = httpx.get("http://127.0.0.1:18081/sw.js")
    check("service worker served without login", sw.status_code == 200 and b"showNotification" in sw.content)
    check("service worker never shows the command", b"command" not in sw.content.lower().replace(b"a command is waiting", b""))
    check("push key needs login", httpx.get("http://127.0.0.1:18081/push/key").status_code == 401)
    key = ui.get("/push/key").text
    check("push key is a public key", len(key) in (86, 87) and key.isascii())
    good = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "x" * 87, "auth": "y" * 22}}
    hdr = {"x-csrf": csrf}
    check("subscribe needs the CSRF token", ui.post("/push/subscribe", json=good).status_code == 403)
    check("subscribe refuses unknown hosts", ui.post("/push/subscribe", json={**good, "endpoint": "https://evil.example/x"}, headers=hdr).status_code == 400)
    check("subscribe refuses plain http", ui.post("/push/subscribe", json={**good, "endpoint": "http://fcm.googleapis.com/x"}, headers=hdr).status_code == 400)
    check("subscribe accepts a real-looking one", ui.post("/push/subscribe", json=good, headers=hdr).status_code == 200)
    api.post("/api/requests", json={"command": "touch /tmp/zz", "reason": "t", "undo": "rm /tmp/zz"})
    time.sleep(0.5)
    audit_log = open(os.path.join(tmp, "data", "audit.jsonl")).read()
    check("a waiting command triggers a push", "push_dry_run" in audit_log)
    n1 = audit_log.count("push_dry_run")
    api.post("/api/requests", json={"command": "ls /tmp", "reason": "t", "undo": ""})
    time.sleep(0.5)
    check("look-only commands do not push", open(os.path.join(tmp, "data", "audit.jsonl")).read().count("push_dry_run") == n1)
    check("page has the notification button and refresh", "pnb" in ui.get("/").text and "location.reload" in ui.get("/").text)

    # 5d. undo button
    def n_undo():
        return ui.get("/").text.count("action=/undo")
    base = n_undo()  # the earlier marker test already ran, so it may already have one
    u1 = api.post("/api/requests", json={"command": "touch /tmp/u1", "reason": "t", "undo": "rm /tmp/u1"}).json()["id"]
    ui.post("/decide", data={"csrf": csrf, "id": u1, "do": "approve"})
    check("no undo button before it has run", n_undo() == base)
    api.post(f"/api/requests/{u1}/result", json={"exit_code": 0, "stdout": "", "stderr": ""})
    check("undo button shows after it ran", n_undo() == base + 1)
    pre = ui.get("/").text.count("<pre>")
    ui.post("/undo", data={"csrf": "bad", "id": u1})
    check("undo needs the CSRF token", ui.get("/").text.count("<pre>") == pre)
    ui.post("/undo", data={"csrf": csrf, "id": u1})
    page = ui.get("/").text
    check("undo files a NEW request that still needs a tap", page.count("<pre>") == pre + 1 and "<pre>rm /tmp/u1</pre>" in page)
    check("undo button is gone after use", n_undo() == base)
    ui.post("/undo", data={"csrf": csrf, "id": u1})
    check("undo cannot be filed twice", ui.get("/").text.count("<pre>rm /tmp/u1</pre>") == 1)
    u2 = api.post("/api/requests", json={"command": "touch /tmp/u2", "reason": "t", "undo": "restore the backup"}).json()["id"]
    ui.post("/decide", data={"csrf": csrf, "id": u2, "do": "approve"})
    api.post(f"/api/requests/{u2}/result", json={"exit_code": 0, "stdout": "", "stderr": ""})
    check("no undo button for a sentence", n_undo() == base)

    # 5e. collapsed log entries
    lng = "x" * 300
    l1 = api.post("/api/requests", json={"command": "ls /tmp", "reason": lng, "undo": ""}).json()["id"]
    pg = ui.get("/").text
    check("log entries are collapsible with a short title", "<details" in pg and "<summary>" in pg and lng not in pg.split("<summary>")[1].split("</summary>")[0])
    check("full reason is inside the entry", lng in pg)
    check("page does not reload while a detail is open", "details[open]" in pg)

    # 5f. connector waits for the tap instead of making Ed type "approved"
    w1 = api.post("/api/requests", json={"command": "touch /tmp/w1", "reason": "t", "undo": "rm /tmp/w1"}).json()["id"]
    w2 = api.post("/api/requests", json={"command": "touch /tmp/w2", "reason": "t", "undo": "rm /tmp/w2"}).json()["id"]
    ui.post("/decide", data={"csrf": csrf, "id": w2, "do": "deny"})
    snippet = ("import json,sys,time,shell;t=time.time();a=shell.wait(sys.argv[1],3);b=shell.wait(sys.argv[2],3);"
               "print(json.dumps([a,b,round(time.time()-t)]))")
    p = subprocess.run([sys.executable, "-c", snippet, w1, w2], cwd=HERE, capture_output=True, text=True,
                       env={**os.environ, "APPROVER_URL": "http://127.0.0.1:18080", "INTERNAL_TOKEN": TOK})
    a, b, took = json.loads(p.stdout.strip().splitlines()[-1])
    check("wait returns pending with a note after the time limit", a["status"] == "pending" and "command_status" in a["note"])
    check("wait returns right away when denied", b["status"] == "denied" and 3 <= took <= 6)

    # 5g. auto-approve mode
    ui.post("/auto-on", data={"csrf": csrf, "pin": "000000", "minutes": "15"})
    a1 = api.post("/api/requests", json={"command": "touch /tmp/a1", "reason": "t", "undo": "rm /tmp/a1"}).json()
    check("wrong PIN does not turn auto-approve on", a1["status"] == "pending")
    ui.post("/auto-on", data={"csrf": csrf, "pin": PIN, "minutes": "15"})
    check("page shows auto-approve is ON", "AUTO-APPROVE IS ON" in ui.get("/").text)
    a2 = api.post("/api/requests", json={"command": "touch /tmp/a2", "reason": "t", "undo": "rm /tmp/a2"}).json()
    check("with auto-approve on, a change is approved without a tap", a2["status"] == "approved")
    a3 = api.post("/api/requests", json={"command": "sudo docker restart caddy", "reason": "t", "undo": "x"}).json()
    check("Docker on protected containers still waits for a tap", a3["status"] == "pending")
    check("the page says why it is waiting", "Auto-approve is on, but this waits" in ui.get("/").text)
    a3b = api.post("/api/requests", json={"command": "sudo -u deepdivered git -C /opt/ubooquity-companion pull", "reason": "t", "undo": "x"}).json()
    check("a folder named like a protected container does NOT block auto-approve", a3b["status"] == "approved")
    check("auto-approved items are labelled in the log", "auto-approve mode" in ui.get("/").text)
    ui.post("/auto-off", data={"csrf": csrf})
    a4 = api.post("/api/requests", json={"command": "touch /tmp/a4", "reason": "t", "undo": "rm /tmp/a4"}).json()
    check("turning it off stops it at once", a4["status"] == "pending" and "AUTO-APPROVE IS ON" not in ui.get("/").text)
    ui.post("/auto-on", data={"csrf": csrf, "pin": PIN, "minutes": "60"})
    ui.post("/kill", data={"csrf": csrf})
    ui.post("/unkill", data={"csrf": csrf})
    a5 = api.post("/api/requests", json={"command": "touch /tmp/a5", "reason": "t", "undo": "rm /tmp/a5"}).json()
    check("kill switch turns auto-approve off", a5["status"] == "pending")

    # 6. kill switch
    ui.post("/kill", data={"csrf": csrf})
    check("kill switch denies pending", api.get(f"/api/requests/{rid}").json()["status"] == "denied")
    check("kill switch refuses new requests", api.post("/api/requests", json={"command": "ls", "reason": "", "undo": ""}).status_code == 503)
    open(os.path.join(conf, "DISABLED"), "w").close()
    check("host kill file stops the runner", "kill switch" in runner(g).get("refused", ""))
    check("no internal access without the token", httpx.get("http://127.0.0.1:18080/api/requests/x").status_code == 401)
finally:
    srv.terminate()
print("ALL PASSED" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
