"""Shell access with approval.

The connector can ask for a command to run, but it cannot approve one: only the approval
service can sign "approved", and the host runner checks that signature against the exact
command text before running anything. This file only files requests, carries approved ones to
the host over SSH, and reports results.

Settings:
  APPROVER_URL        e.g. http://approver:8080
  INTERNAL_TOKEN      bearer token for the approver's internal port
  SSH_HOST            address of hal9000 as seen from the container (default host.docker.internal)
  SSH_USER            default claude-ops
  SSH_PORT            default 22 (hal9000 uses 222)
  SSH_PRIVATE_KEY_B64 base64 of the private key (the host side only allows the runner with it)
  SSH_KNOWN_HOSTS     one known_hosts line for the host (pins the server so nobody can impersonate it)
"""
import base64
import json
import os
import subprocess
import threading
import time

import httpx

APPROVER = os.environ.get("APPROVER_URL", "").rstrip("/")
TOKEN = os.environ.get("INTERNAL_TOKEN", "")
SSH_HOST = os.environ.get("SSH_HOST", "host.docker.internal")
SSH_USER = os.environ.get("SSH_USER", "claude-ops")
SSH_PORT = os.environ.get("SSH_PORT", "22")
KEY_DIR = os.environ.get("SSH_DIR", "/tmp/ssh")
ENABLED = bool(APPROVER)

_http = httpx.Client(timeout=20.0, headers={"authorization": f"Bearer {TOKEN}"})
_exec_lock = threading.Lock()


class ShellError(Exception):
    pass


def _prepare_ssh() -> str:
    os.makedirs(KEY_DIR, mode=0o700, exist_ok=True)
    key, kh = os.path.join(KEY_DIR, "id"), os.path.join(KEY_DIR, "known_hosts")
    if not os.path.exists(key):
        b64 = os.environ.get("SSH_PRIVATE_KEY_B64", "")
        known = os.environ.get("SSH_KNOWN_HOSTS", "")
        if not b64 or not known:
            raise ShellError("SSH key or host key is not set up yet.")
        with open(key, "wb") as f:
            f.write(base64.b64decode(b64))
        os.chmod(key, 0o600)
        line = known.strip().strip('"')
        if SSH_PORT != "22" and not line.startswith("["):
            host, _, rest = line.partition(" ")
            line = f"[{host}]:{SSH_PORT} {rest}"  # known_hosts format for a non-standard port
        with open(kh, "w") as f:
            f.write(line + "\n")
    return key


def _post(path: str, body: dict):
    try:
        r = _http.post(f"{APPROVER}{path}", json=body)
    except httpx.HTTPError as e:
        raise ShellError(f"Could not reach the approval service ({e.__class__.__name__}).") from e
    if r.status_code >= 400:
        raise ShellError(r.json().get("error", f"approval service said HTTP {r.status_code}"))
    return r.json()


def _get(path: str):
    try:
        r = _http.get(f"{APPROVER}{path}")
    except httpx.HTTPError as e:
        raise ShellError(f"Could not reach the approval service ({e.__class__.__name__}).") from e
    if r.status_code >= 400:
        raise ShellError(r.json().get("error", f"approval service said HTTP {r.status_code}"))
    return r.json()


def _run_on_host(req: dict) -> dict:
    key = _prepare_ssh()
    payload = json.dumps({k: req[k] for k in ("id", "command", "expires", "token")})
    argv = ["ssh", "-i", key, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={os.path.join(KEY_DIR, 'known_hosts')}",
            "-o", "ConnectTimeout=10", "-p", SSH_PORT, f"{SSH_USER}@{SSH_HOST}"]
    try:
        p = subprocess.run(argv, input=payload.encode(), capture_output=True, timeout=330)
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "stdout": "", "stderr": "The host did not answer in time."}
    try:
        out = json.loads(p.stdout.decode() or "{}")
    except ValueError:
        out = {}
    if "refused" in out:
        return {"exit_code": None, "stdout": "", "stderr": f"Host refused: {out['refused']}"}
    if "exit_code" not in out:
        return {"exit_code": None, "stdout": "", "stderr": f"SSH failed: {p.stderr.decode()[:300]}"}
    return out


WATCH_SECONDS = 900  # a bit longer than the approval's own lifetime (APPROVAL_TTL, default 600)
_watch: dict[str, float] = {}  # request id -> when we started watching it
_watch_lock = threading.Lock()
_watch_thread = None


def _watcher():
    """Runs a request the moment Ed taps Approve, even if Claude's call has already returned or the
    thread has gone quiet. It does exactly what advance() does for a tap: the approver's signature is
    still checked by the host, one request runs once, and nothing new can run without a tap."""
    while True:
        time.sleep(2)
        with _watch_lock:
            ids = list(_watch)
        if not ids:
            continue
        for rid in ids:
            try:
                st = advance(rid)
                done = st.get("status") not in ("pending", "approved")
            except ShellError:
                done = time.time() - _watch.get(rid, 0) > WATCH_SECONDS
            if done or time.time() - _watch.get(rid, 0) > WATCH_SECONDS:
                with _watch_lock:
                    _watch.pop(rid, None)


def _start_watching(rid: str):
    global _watch_thread
    with _watch_lock:
        _watch[rid] = time.time()
        if _watch_thread is None or not _watch_thread.is_alive():
            _watch_thread = threading.Thread(target=_watcher, daemon=True, name="tap-watcher")
            _watch_thread.start()


def request(command: str, reason: str, undo: str) -> dict:
    r = _post("/api/requests", {"command": command, "reason": reason, "undo": undo})
    if r.get("status") in ("pending", "approved"):
        _start_watching(r["id"])
    return r


def advance(rid: str) -> dict:
    """Look at a request; if it is approved and not yet run, run it on the host once."""
    if not rid.isalnum() or len(rid) > 32:
        raise ShellError("That is not a valid request id.")
    with _exec_lock:  # one command at a time
        st = _get(f"/api/requests/{rid}")
        if st["status"] == "approved":
            res = _run_on_host(st)
            _post(f"/api/requests/{rid}/result", res)
            return {"id": rid, "status": "executed", "result": res}
        return st


def wait(rid: str, seconds: int = 50) -> dict:
    """Like advance(), but if Ed has not answered yet, keep checking for a while so he never has to tell Claude 'approved'.
    Stops early when the request is approved (and runs), denied or expired."""
    deadline = time.time() + max(0, seconds)
    while True:
        st = advance(rid)
        if st.get("status") != "pending" or time.time() >= deadline:
            if st.get("status") == "pending":
                st["note"] = ("NOT FINISHED. Ed has not tapped Approve yet. Do NOT end your turn and do NOT ask Ed to confirm: "
                              "call command_status with this same id right now to keep waiting. Once he taps, the command runs by itself.")
            return st
        time.sleep(2)
