#!/usr/bin/env python3
"""hv_after.py: host-side second half of a harvest (started by hv.sh start, runs as root, detached).
harvest_job.py finishes the text, tables and profile step, then stops with state 'tables done, Docling step next'. This script then:
  1. runs docling_pass.py in the harvest-ocr-docling container on this job's books (failing roll tables only),
  2. re-runs tables4.py on those books so the Docling reads that pass the text checks are applied (the rest get review:claude),
  3. rebuilds the master index (unless the job had 'noindex'), and writes the final _job_status.json (state 'done').
Skipped when the job was started with the 'nodocling' flag. harvest_stop kills this script and its containers.
Usage: hv_after.py <target> [flags...]   Env for tests: HV_OUT (harvest folder), HV_EXTRAS (books root)."""
import sys, os, json, time, re, subprocess
R = "/portainer/Files/AppData/Config/mythic-atd-solo"; T = "/portainer/Files/AppData/Config/hal9000-ops/tools/harvest"
EXT = os.environ.get("HV_EXTRAS", R + "/extras"); OUT = os.environ.get("HV_OUT", EXT + "/harvest")
target = sys.argv[1]; flags = set(sys.argv[2:]); CPUS = os.environ.get("HV_CPUS", "8"); MEM = os.environ.get("HV_MEM", "16g"); WANT = "tables done, Docling step next"
def slug_of(rel):
    return re.sub(r"\W+", "-", os.path.splitext(os.path.basename(rel))[0]).strip("-").lower()[:50]
def st(**kw):
    kw["updated"] = time.strftime("%Y-%m-%d %H:%M:%S"); p = OUT + "/_job_status.json"
    json.dump(kw, open(p + ".tmp", "w")); os.replace(p + ".tmp", p); os.chown(p, 1000, 100)
def log(s):
    with open(OUT + "/_job.log", "a") as f: f.write(s + "\n")
def dock(img, entry, args, name, extra=()):
    while os.environ.get("HV_NOWAIT") is None and subprocess.run(["/portainer/Files/AppData/Config/hal9000-ops/tools/harvest/edits_busy.sh"]).returncode == 0: time.sleep(30)
    cmd = ["docker", "run", "--rm", "--name", name, "--user", "1000:100", "--cpus", CPUS, "--memory", MEM, "--memory-swap", MEM, "-e", "PYTHONWARNINGS=ignore", "-e", "HOME=/tmp", "-e", "HF_HUB_OFFLINE=1", "-v", T + "/ocr-bakeoff/models:/models", *extra,
           "--entrypoint", "python", "-v", EXT + ":/extras:ro", "-v", T + ":/t:ro", "-v", OUT + ":/out", img, entry, *args]
    return subprocess.run(cmd, capture_output=True, text=True)
def alive():
    return "harvest-job" in subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
def main():
    while alive(): time.sleep(20)
    try: s = json.load(open(OUT + "/_job_status.json"))
    except Exception: return
    if s.get("state") != WANT: return   # job failed, was stopped, or ran with nodocling
    base = {k: v for k, v in s.items() if k not in ("state", "updated", "docling_applied", "left_for_claude_review", "master_index")}
    books = []
    for ln in open(OUT + "/_job_order.tsv").read().splitlines()[1:]:
        rel = ln.split("\t", 3)[-1].strip()
        if rel and os.path.exists(OUT + "/" + slug_of(rel) + "/tables4.json"): books.append((slug_of(rel), rel))
    with open(OUT + "/_after_books.txt", "w") as f: f.write("".join("%s=%s\n" % b for b in books))
    for s_, _ in books:   # the scan container makes these as root; Docling and tables4 run as 1000:100
        subprocess.run(["chown", "-R", "1000:100", OUT + "/" + s_])
    st(state="reading hard tables with Docling", **base); log("Docling step: %d books" % len(books))
    r = dock("harvest-ocr-docling", "/t/docling_pass.py", ["/out", "/extras", "--books-file", "/out/_after_books.txt"], "harvest-docling")
    log((r.stdout.strip()[-400:] + " " + r.stderr.strip()[-200:]).strip())
    only = [s_ for s_, _ in books if os.path.exists(OUT + "/" + s_ + "/docling4.json")]
    with open(OUT + "/_after_only.txt", "w") as f: f.write("\n".join(only) + "\n")
    st(state="applying Docling reads", **base)
    r = dock("harvest-ocr", "/t/tables4.py", ["/out", "/extras"] + ["%s=%s" % b for b in books if b[0] in only], "harvest-tables", ("-e", "NOINDEX=1", "-e", "ONLY=/out/_after_only.txt"))
    log((r.stdout.strip()[-300:] + " " + r.stderr.strip()[-200:]).strip())
    idx = ""
    if "noindex" not in flags:
        st(state="building master index", **base)
        r = dock("harvest-ocr", "/t/tables3.py", ["index", "/out"], "harvest-index")
        idx = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "index failed: " + r.stderr.strip()[-200:]
        log(idx)
    ap = rv = 0
    for s_, _ in books:
        try:
            for t in json.load(open(OUT + "/" + s_ + "/tables4.json")):
                ap += t.get("profile") == "docling"; rv += "review:claude" in t.get("flags", [])
        except Exception: pass
    st(state="done", docling_applied=ap, left_for_claude_review=rv, master_index=idx or "not built (switched off)", **base); log("DONE (with Docling)")
main()
