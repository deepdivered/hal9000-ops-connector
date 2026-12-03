"""Approval-gated file access outside the downloads folder, plus delete inside it.
Used by pool_files.register. Everything outside downloads runs on hal9000 through the approval service (shell.request)."""
import os
import shlex
import shutil

from pool_files import POOL_HOST_DIR, MAX_FILE, PoolError, resolve, _rel, _root

# ---------------------------------------------------------------------------------------------
# Outside downloads: approval-gated, executed on the host by the approval flow (shell.request).
# ---------------------------------------------------------------------------------------------
STAGE = "from-hal9000"   # downloads/from-hal9000/ holds copies fetched from elsewhere
# Real paths (after realpath -m on the host) matching these are never read, listed, copied or deleted.
DENY_ANY = ["/proc/*", "/sys/*", "/dev/*", "/etc/shadow*", "/etc/gshadow*", "/etc/sudoers*", "/etc/ssh/ssh_host_*",
            "*/.ssh/*", "*/.ssh", "*/id_rsa*", "*/id_ed25519*", "*/id_ecdsa*", "*/id_dsa*", "*.pem", "*.key",
            "*/.env", "*/.env.*", "*.env", "*/.git-credentials", "*/.netrc", "*/.aws/*", "*/.gnupg/*",
            "/portainer/Files/AppData/Config/hal9000-ops", "/portainer/Files/AppData/Config/hal9000-ops/*"]
# Extra places that may not be written, replaced or deleted.
DENY_WRITE = ["/etc/passwd*", "/etc/group*", "/etc/ssh/*", "/etc/cron*", "/boot/*", "/bin/*", "/sbin/*", "/lib/*",
              "/lib64/*", "/usr/*", "*/authorized_keys*", "/", "/srv/mergerfs/storage/storage", "/srv/mergerfs/storage/storage/downloads"]
MAX_OUT_PATH = 600


def host_path(path: str) -> str:
    """A clean absolute path on hal9000 for the approval command. Refuses anything odd."""
    raw = str(path or "").strip().replace("\\", "/")
    if not raw.startswith("/"):
        raise PoolError("outside-downloads paths must be absolute, like /srv/dev-disk-by-label-x/file.txt")
    if any(c in raw for c in "\x00\n\r") or len(raw) > MAX_OUT_PATH:
        raise PoolError("that path is not valid")
    if ".." in raw.split("/"):
        raise PoolError("'..' is not allowed in a path")
    return os.path.normpath(raw)


def _case(patterns, msg, code=3):
    pats = "|".join(patterns)  # constants, unquoted on purpose so * works as a glob
    return f"case \"$r\" in {pats}) echo {shlex.quote(msg)}; exit {code};; esac"


def _real(var: str, path: str) -> str:
    return f"{var}=$(realpath -m -- {shlex.quote(path)})"


def _in_pool(p: str) -> bool:
    return p == POOL_HOST_DIR or p.startswith(POOL_HOST_DIR + "/")


def cmd_list(path: str):
    p = host_path(path)
    cmd = (f"{_real('r', p)} && {_case(DENY_ANY, 'REFUSED: secrets location')} && "
           f"sudo ls -la --time-style=long-iso -- \"$r\" | head -n 300")
    return cmd, f"List the folder {p} on hal9000 (names, sizes, dates only; nothing is copied)", "no undo needed, nothing changes"


def cmd_fetch(path: str, name: str = ""):
    p = host_path(path)
    base = name or os.path.basename(p) or "root"
    if "/" in base or base.startswith(".") or "\x00" in base:
        raise PoolError("name must be a plain file name")
    dest = f"{POOL_HOST_DIR}/{STAGE}/{base}"
    q = shlex.quote
    cmd = (f"{_real('r', p)}; {_case(DENY_ANY, 'REFUSED: secrets location')}; "
           "[ -f \"$r\" ] || { echo 'not a regular file'; exit 4; }; "
           f"[ \"$(sudo stat -c %s -- \"$r\")\" -le {MAX_FILE} ] || {{ echo 'file too big (limit {MAX_FILE // 1024 ** 2} MB)'; exit 5; }}; "
           f"sudo mkdir -p {q(os.path.dirname(dest))} && sudo cp --no-preserve=mode,ownership -- \"$r\" {q(dest)} && "
           f"sudo chmod 664 {q(dest)} && sudo ls -l -- {q(dest)}")
    return (cmd, f"COPY A FILE OUT OF hal9000: read {p} and place a copy at downloads/{STAGE}/{base} so Claude can read it",
            f"sudo rm -f -- {q(dest)}", f"downloads/{STAGE}/{base}")


def cmd_push(source_full: str, source_rel: str, dest: str, overwrite: bool):
    d = host_path(dest)
    if _in_pool(d):
        raise PoolError("that destination is inside downloads; use pool_upload for that")
    q = shlex.quote
    src = f"{POOL_HOST_DIR}/{source_rel}"
    noclobber = "" if overwrite else "[ ! -e \"$r\" ] || { echo 'already exists (overwrite not allowed)'; exit 6; }; "
    cmd = (f"{_real('r', d)}; {_case(DENY_ANY + DENY_WRITE, 'REFUSED: protected location')}; {noclobber}"
           f"sudo mkdir -p -- \"$(dirname \"$r\")\" && sudo cp --no-preserve=ownership -- {q(src)} \"$r\" && sudo ls -l -- \"$r\"")
    return (cmd, f"COPY A FILE ONTO hal9000: write downloads/{source_rel} to {d}"
            + (" (REPLACES an existing file)" if overwrite else " (will not replace an existing file)"),
            "no undo possible" if overwrite else f"sudo rm -f -- {q(d)}")


def _run_gated(cmd, reason, undo):
    import shell
    try:
        r = shell.request(cmd, reason, undo)
        return shell.wait(r["id"])
    except shell.ShellError as e:
        raise PoolError(str(e))


def delete_path(path: str, recursive: bool = False) -> dict:
    """Delete a file (or folder) inside downloads. No tap is needed here. If the files are root-owned and the connector
    is not allowed to remove them, it falls back to a sudo rm that waits for Ed's Approve tap."""
    full = resolve(path, must_exist=True)
    root = _root()
    if full == root:
        raise PoolError("the downloads folder itself cannot be deleted")
    rel = _rel(full)
    isdir = os.path.isdir(full) and not os.path.islink(full)
    if isdir and not recursive:
        try:
            os.rmdir(full)
            return {"deleted": f"downloads/{rel}", "kind": "empty folder"}
        except OSError as e:
            if os.listdir(full):
                raise PoolError(f"downloads/{rel} is a folder with files in it; set recursive to true to delete it and everything in it")
            return _delete_with_sudo(full, rel, False, e)
    try:
        if isdir:
            shutil.rmtree(full)
        else:
            os.remove(full)
        return {"deleted": f"downloads/{rel}", "kind": "folder and contents" if isdir else "file"}
    except PermissionError as e:
        return _delete_with_sudo(full, rel, isdir, e)


def _delete_with_sudo(full: str, rel: str, isdir: bool, err) -> dict:
    target = f"{POOL_HOST_DIR}/{rel}"
    cmd = f"sudo rm {'-rf' if isdir else '-f'} -- {shlex.quote(target)}"
    st = _run_gated(cmd, f"DELETE {'FOLDER AND EVERYTHING IN IT' if isdir else 'FILE'} {target} (it is root-owned, so the connector cannot remove it itself)", "no undo possible, deleted files are gone")
    return {"deleted_via_approval": f"downloads/{rel}", "approval": st}


def register_outside(server, _j):
    def safe(fn, *a, **kw):
        try:
            return _j(fn(*a, **kw))
        except PoolError as e:
            return f"Error: {e}"
        except OSError as e:
            return f"Error: could not do that ({e.__class__.__name__}: {e.strerror or e})"

    GATE = (" Anything outside downloads needs Ed's Approve tap in the approvals app: he sees the exact path and direction, and the call waits "
            "about 50 seconds for it. If the answer says NOT FINISHED, call command_status with the id until it is executed, denied or expired. "
            "Keys, .env files, shadow/sudoers and the connector's own config are always refused.")

    def outside_list(path: str) -> dict:
        cmd, why, undo = cmd_list(path)
        return _run_gated(cmd, why, undo)

    def fetch(path: str, name: str = "") -> dict:
        cmd, why, undo, rel = cmd_fetch(path, name)
        st = _run_gated(cmd, why, undo)
        st["then"] = f"If executed, read it with pool_download path={rel}"
        return st

    def push(source: str, dest: str, overwrite: bool = False) -> dict:
        src = resolve(source, must_exist=True)
        if not os.path.isfile(src):
            raise PoolError("source must be a file inside downloads (upload it first with pool_upload)")
        cmd, why, undo = cmd_push(src, _rel(src), dest, overwrite)
        return _run_gated(cmd, why, undo)

    @server.tool(description="List a folder anywhere on hal9000 (absolute path, e.g. /srv/dev-disk-by-uuid-x/media). Names, sizes and dates only." + GATE)
    def pool_outside_list(path: str) -> str:
        return safe(outside_list, path)

    @server.tool(description="Copy a file from anywhere on hal9000 (absolute path, up to 200 MB) into downloads/from-hal9000/ so you can read it with pool_download." + GATE)
    def pool_fetch(path: str, name: str = "") -> str:
        return safe(fetch, path, name)

    @server.tool(description="Copy a file you already uploaded into downloads (`source`, path inside downloads) to an absolute path anywhere on hal9000 (`dest`). Never replaces an existing file unless overwrite is true." + GATE)
    def pool_push(source: str, dest: str, overwrite: bool = False) -> str:
        return safe(push, source, dest, overwrite)

    @server.tool(description="Delete a file or folder inside the downloads folder of Ed's drive pool (no tap needed). A folder with files needs recursive true. If the file is root-owned and cannot be removed directly, it asks for Ed's Approve tap and does a sudo rm. Cannot touch anything outside downloads.")
    def pool_delete(path: str, recursive: bool = False) -> str:
        return safe(delete_path, path, recursive)

