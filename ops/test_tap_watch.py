"""A command runs as soon as Ed taps Approve, even if nobody is waiting on it.
Run:  python test_tap_watch.py   (real approver on ports 18290/18291; the host step is faked, nothing is run anywhere)
"""
import os, re, subprocess, sys, tempfile, time
import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
PIN, TOK = "123456", "t" * 40
env = {**os.environ, "SIGNING_SECRET": "s" * 40, "INTERNAL_TOKEN": TOK, "APPROVE_PIN": PIN, "DATA_DIR": tempfile.mkdtemp(),
       "PUSH_DRY_RUN": "1", "INTERNAL_PORT": "18290", "UI_PORT": "18291"}
os.environ.update(APPROVER_URL="http://127.0.0.1:18290", INTERNAL_TOKEN=TOK)
sys.path.insert(0, HERE)
import shell  # noqa: E402

ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)

runs = []
shell._run_on_host = lambda req: (runs.append(req["command"]) or {"exit_code": 0, "stdout": "done", "stderr": ""})
p = subprocess.Popen([sys.executable, os.path.join(HERE, "approver", "server.py")], env=env)
time.sleep(1.5)
try:
    ui = httpx.Client(base_url="http://127.0.0.1:18291", follow_redirects=True)
    csrf = re.search(r"name=csrf value=(\w+)", ui.post("/login", data={"pin": PIN}).text).group(1)
    r = shell.request("touch /tmp/zz", "t", "rm /tmp/zz")
    st = shell.wait(r["id"], seconds=1)
    check("pending result says to call command_status again", st["status"] == "pending" and "command_status" in st["note"] and "NOT FINISHED" in st["note"])
    check("nothing ran before the tap", runs == [])
    # nobody is waiting any more; Ed taps
    ui.post("/decide", data={"csrf": csrf, "id": r["id"], "do": "approve"})
    time.sleep(5)
    check("it ran by itself after the tap, exactly once", runs == ["touch /tmp/zz"])
    st = shell.wait(r["id"], seconds=1)
    check("command_status then returns the finished output", st["status"] == "executed" and st["result"]["stdout"] == "done")
    check("asking again does not run it twice", runs == ["touch /tmp/zz"])
    # denied request is dropped and never runs
    r2 = shell.request("touch /tmp/yy", "t", "x")
    ui.post("/decide", data={"csrf": csrf, "id": r2["id"], "do": "deny"})
    time.sleep(5)
    check("a denied request never runs", runs == ["touch /tmp/zz"])
    check("finished requests are no longer watched", r["id"] not in shell._watch and r2["id"] not in shell._watch)
finally:
    p.terminate()
print("ALL PASSED" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
