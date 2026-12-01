"""Auto-approve across an approver restart: restore, expiry, kill switch, 24h cap, audit and banner.
Run:  python test_auto_restore.py     (starts the real approver on ports 18190/18191; touches nothing else)
"""
import json, os, re, subprocess, sys, tempfile, time
import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
PIN, TOK = "123456", "t" * 40
data = tempfile.mkdtemp()
env = {**os.environ, "SIGNING_SECRET": "s" * 40, "INTERNAL_TOKEN": TOK, "APPROVE_PIN": PIN, "DATA_DIR": data,
       "PUSH_DRY_RUN": "1", "INTERNAL_PORT": "18190", "UI_PORT": "18191"}
ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


def start():
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "approver", "server.py")], env=env)
    time.sleep(1.5)
    return p


def session():
    ui = httpx.Client(base_url="http://127.0.0.1:18191", follow_redirects=True)
    csrf = re.search(r"name=csrf value=(\w+)", ui.post("/login", data={"pin": PIN}).text).group(1)
    return ui, csrf


def asks():
    r = httpx.post("http://127.0.0.1:18190/api/requests", headers={"authorization": f"Bearer {TOK}"},
                   json={"command": "touch /tmp/x", "reason": "t", "undo": "rm /tmp/x"})
    return r.json()["status"] if r.status_code == 200 else r.status_code


def audits():
    return [json.loads(l) for l in open(os.path.join(data, "audit.jsonl"))]


def restart(p):
    p.terminate(); p.wait()
    return start()


def set_state(**kw):
    f = os.path.join(data, "state.json")
    d = json.load(open(f)); d["state"].update(kw); json.dump(d, open(f, "w"))


p = start()
try:
    ui, csrf = session()
    ui.post("/auto-on", data={"csrf": csrf, "pin": PIN, "minutes": "60"})
    check("auto-approve works before restart", asks() == "approved")
    p = restart(p)
    ui, csrf = session()
    check("still on after a restart (restore)", asks() == "approved")
    page = ui.get("/").text
    check("banner says it carried over a restart", "carried over a restart" in page)
    check("audit has auto_restored", any(a["event"] == "auto_restored" for a in audits()))
    ui.post("/auto-off", data={"csrf": csrf})
    p = restart(p)
    check("turned off by hand stays off after restart", asks() == "pending")

    # expiry: end time already passed -> stays off
    ui, csrf = session()
    ui.post("/auto-on", data={"csrf": csrf, "pin": PIN, "minutes": "15"})
    p.terminate(); p.wait(); set_state(auto_until=time.time() - 5); p = start()
    check("expired auto-approve is not restored", asks() == "pending")
    check("expired: banner not shown", "AUTO-APPROVE IS ON" not in session()[0].get("/").text)

    # kill switch on -> not restored, even if the end time is in the future
    ui, csrf = session()
    ui.post("/auto-on", data={"csrf": csrf, "pin": PIN, "minutes": "60"})
    p.terminate(); p.wait(); set_state(killed=True, auto_until=time.time() + 3000); p = start()
    ui, csrf = session()
    check("kill switch on: still refusing after restart", asks() == 503)
    ui.post("/unkill", data={"csrf": csrf})
    check("kill switch on at restart: auto-approve not restored", asks() == "pending")
    check("audit says why it was not restored", any(a["event"] == "auto_not_restored" for a in audits()))

    # 'until I turn it off' is capped at 24 hours, and an old longer value is cut to 24h
    ui, csrf = session()
    ui.post("/auto-on", data={"csrf": csrf, "pin": PIN, "minutes": "-1"})
    st = json.load(open(os.path.join(data, "state.json")))["state"]
    check("'until I turn it off' ends within 24 hours", 86300 < st["auto_until"] - time.time() <= 86400)
    p.terminate(); p.wait(); set_state(auto_until=time.time() + 86400 * 365); p = start()
    st = json.load(open(os.path.join(data, "state.json")))
    left = json.loads(open(os.path.join(data, "audit.jsonl")).read().strip().splitlines()[-1])["seconds_left"]
    check("a longer saved end time is cut to 24h on restore", left <= 86400)

    # PIN still needed to turn it on
    ui, csrf = session()
    ui.post("/auto-off", data={"csrf": csrf})
    ui.post("/auto-on", data={"csrf": csrf, "pin": "000000", "minutes": "60"})
    check("wrong PIN still cannot turn it on", asks() == "pending")
finally:
    p.terminate()
print("ALL PASSED" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
