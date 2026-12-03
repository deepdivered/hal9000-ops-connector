"""Rules for the drive pool file tools. Needs no server:  python test_pool_files.py"""
import base64
import hashlib
import os
import tempfile

tmp = tempfile.mkdtemp()
pool, outside = os.path.join(tmp, "downloads"), os.path.join(tmp, "secret")
os.makedirs(pool)
os.makedirs(outside)
open(os.path.join(outside, "pw.txt"), "w").write("nope")
os.symlink(outside, os.path.join(pool, "link"))
os.symlink(os.path.join(outside, "pw.txt"), os.path.join(pool, "linkfile"))
os.environ["POOL_DIR"] = pool
os.environ["POOL_HOST_DIR"] = "/srv/pool/downloads"

import pool_files as p  # noqa: E402
import pool_outside as po  # noqa: E402

failed = 0


def check(name, ok):
    global failed
    if not ok:
        failed += 1
        print("FAILED:", name)


def refused(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except p.PoolError:
        return True
    return False


b64 = lambda b: base64.b64encode(b).decode()

# --- paths that must be refused ---
for bad in ["../secret/pw.txt", "a/../../secret/pw.txt", "/etc/passwd", "/srv/pool/other/x", "link/pw.txt",
            "linkfile", "x\x00y", "a/b/c/d/e/f/g/h/i/j"]:
    check(f"resolve refuses {bad!r}", refused(p.resolve, bad))
check("download refuses link out", refused(p.download_chunk, "linkfile"))
check("download refuses link folder", refused(p.download_chunk, "link/pw.txt"))
check("upload refuses ..", refused(p.upload_chunk, "../x.txt", b64(b"x")))
check("upload refuses absolute outside", refused(p.upload_chunk, "/tmp/x.txt", b64(b"x")))
check("upload refuses through link", refused(p.upload_chunk, "link/new.txt", b64(b"x")))
check("upload refuses hidden name", refused(p.upload_chunk, ".hidden", b64(b"x")))
check("upload refuses bad base64", refused(p.upload_chunk, "a.txt", "!!!"))
check("upload refuses folder only", refused(p.upload_chunk, "", b64(b"x")))
check("nothing leaked outside", os.listdir(outside) == ["pw.txt"])

# --- paths that must work (also with the server-side and 'downloads/' spellings) ---
for ok in ["a.txt", "sub/a.txt", "./sub//a.txt", "downloads/a.txt", "/srv/pool/downloads/a.txt", ""]:
    check(f"resolve allows {ok!r}", p.resolve(ok).startswith(os.path.realpath(pool)))

# --- one-shot upload, then download ---
r = p.upload_chunk("docs/hello.txt", b64(b"hello world"))
check("one-shot done", r["done"] and r["bytes"] == 11 and r["sha256"] == hashlib.sha256(b"hello world").hexdigest())
check("file exists in pool", open(os.path.join(pool, "docs", "hello.txt"), "rb").read() == b"hello world")
check("mode 664", oct(os.stat(os.path.join(pool, "docs", "hello.txt")).st_mode & 0o777) == "0o664")
check("no overwrite by default", refused(p.upload_chunk, "docs/hello.txt", b64(b"x")))
check("overwrite works", p.upload_chunk("docs/hello.txt", b64(b"HELLO"), overwrite=True)["bytes"] == 5)
check("text encoding", p.upload_chunk("t.txt", "héllo", encoding="text")["bytes"] == 6)
check("download text", p.download_chunk("t.txt", as_text=True)["text"] == "héllo")

# --- chunked upload ---
data = os.urandom(1000)
r1 = p.upload_chunk("big.bin", b64(data[:400]), 0, final=False)
check("chunk 1 not visible yet", not r1["done"] and not os.path.exists(os.path.join(pool, "big.bin")))
check("wrong offset refused", refused(p.upload_chunk, "big.bin", b64(data[400:]), 399, final=True))
check("hidden temp not listed", all(not e["name"].startswith(".") for e in p.list_dir("")["entries"]))
r2 = p.upload_chunk("big.bin", b64(data[400:]), 400, final=True)
check("chunked sha256", r2["sha256"] == hashlib.sha256(data).hexdigest() and r2["bytes"] == 1000)
check("no temp left", not [n for n in os.listdir(pool) if n.endswith(".uploading")])
check("offset without start refused", refused(p.upload_chunk, "other.bin", b64(b"x"), 5))

# --- chunked download ---
got, off = b"", 0
while True:
    d = p.download_chunk("big.bin", off, 300)
    got += base64.b64decode(d["data_base64"])
    if d["eof"]:
        check("download sha256", d["sha256"] == hashlib.sha256(data).hexdigest())
        break
    off = d["next_offset"]
check("download roundtrip", got == data)
check("binary as_text refused", refused(p.download_chunk, "big.bin", 0, 1000, True))
check("chunk too big refused", refused(p.upload_chunk, "huge.bin", b64(b"x" * (p.MAX_CHUNK + 1))))
check("missing file", refused(p.download_chunk, "nope.txt"))

# --- listing ---
names = [e["name"] for e in p.list_dir("")["entries"]]
check("listing", "docs/" in names and "big.bin" in names)
check("list of link folder refused", refused(p.list_dir, "link"))

# --- delete inside downloads, and outside-path command rules ---
p.upload_chunk("del/x.txt", b64(b"x"))
check("delete needs recursive for folder with files", refused(po.delete_path, "del"))
check("delete file", po.delete_path("del/x.txt")["deleted"] == "downloads/del/x.txt")
check("delete folder", "deleted" in po.delete_path("del"))
check("delete refuses root", refused(po.delete_path, ""))
check("delete refuses link out", refused(po.delete_path, "link/pw.txt"))
for bad in ["relative/x", "/a/../etc/passwd", "/x\ny"]:
    check(f"host_path refuses {bad!r}", refused(po.host_path, bad))
check("push refuses dest in downloads", refused(po.cmd_push, "", "a", "/srv/pool/downloads/y", False))
check("fetch command has deny list", "*.pem" in po.cmd_fetch("/etc/hostname")[0])
print("all good" if not failed else f"{failed} failed")
raise SystemExit(1 if failed else 0)
