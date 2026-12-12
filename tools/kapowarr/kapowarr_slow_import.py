#!/usr/bin/env python3
"""Slow, resumable Kapowarr library importer.

Feeds ONE folder at a time to Kapowarr's own import API, waits between
folders to stay under ComicVine's hourly limit, and never renames or moves
files (rename_files=false).

Default is DRY RUN: it only writes proposals to the review CSV.
Add --apply to actually import confident matches.

Safety rules built in:
  * skips a match if that ComicVine volume is already in Kapowarr, or was
    already used by another folder (Kapowarr would MOVE the second folder's
    files into the first one's folder in that case)
  * only auto-imports when the folder name closely matches the ComicVine title
  * everything else goes to the review CSV for a human to look at
  * Kapowarr hides ComicVine rate-limit errors and returns "no match"; after
    3 no-matches in a row the script sleeps 65 min and retries them
"""
import argparse, csv, difflib, json, os, re, sys, time, urllib.parse, urllib.request, urllib.error

p = argparse.ArgumentParser()
p.add_argument("--url", default="http://192.168.1.111:5656")
p.add_argument("--key-file", default="/home/claude-ops/kapowarr.key",
               help="file containing the Kapowarr API key (Settings > General)")
p.add_argument("--host-root", required=True, help="library root as seen on hal9000")
p.add_argument("--container-root", default="/data/Library/comics",
               help="same folder as seen inside the kapowarr container")
p.add_argument("--state", default="/home/claude-ops/kapowarr_import_state.json")
p.add_argument("--review", default="/home/claude-ops/kapowarr_import_review.csv")
p.add_argument("--delay", type=int, default=90, help="seconds between folders")
p.add_argument("--max-folders", type=int, default=0, help="stop after N folders (0 = all)")
p.add_argument("--min-ratio", type=float, default=0.85, help="folder-vs-title similarity to auto-import")
p.add_argument("--apply", action="store_true", help="really import (default is dry run)")
a = p.parse_args()

KEY = open(a.key_file).read().strip()
CONTENT = (".cbz", ".cbr", ".cb7", ".zip", ".rar", ".7z", ".pdf", ".epub")


def api(method, path, params=None, body=None):
    q = {"api_key": KEY, **(params or {})}
    url = f"{a.url}/api{path}?{urllib.parse.urlencode(q)}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    while True:
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            txt = e.read().decode(errors="replace")
            if e.code in (420, 429) or "rate" in txt.lower() or "420" in txt:
                print(f"[{time.strftime('%H:%M')}] rate limit hit, sleeping 65 min", flush=True)
                time.sleep(65 * 60)
                continue
            raise RuntimeError(f"{e.code} {txt[:300]}")


def norm(s):
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s.lower())
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(s.split())


def leaf_folders(root):
    """Folders that directly contain comic files (never the root itself)."""
    for d, _, files in os.walk(root):
        if d != root and any(f.lower().endswith(CONTENT) for f in files):
            yield d


def library_cv_ids():
    vols = api("GET", "/volumes").get("result", [])
    return {v["comicvine_id"] for v in vols}


state = json.load(open(a.state)) if os.path.exists(a.state) else {"done": {}, "used_cv": []}
used_cv = set(state["used_cv"]) | library_cv_ids()
new_review = not os.path.exists(a.review)
rev = csv.writer(open(a.review, "a", newline=""))
if new_review:
    rev.writerow(["folder", "cv_id", "cv_title", "ratio", "files", "action", "note"])

todo = [d for d in sorted(leaf_folders(a.host_root)) if d not in state["done"]]
print(f"{len(todo)} folders left, delay {a.delay}s, {'APPLY' if a.apply else 'DRY RUN'}", flush=True)

count = 0
# A "no match" is only trusted once a later folder matches successfully;
# after STREAK no-matches in a row we assume the ComicVine limit, sleep, retry.
STREAK = 3
suspect = []
queue = list(todo)
while queue:
    if a.max_folders and count >= a.max_folders:
        break
    d = queue.pop(0)
    count += 1
    cpath = a.container_root + d[len(a.host_root):]
    name = os.path.basename(d)
    try:
        res = api("GET", "/libraryimport", {
            "folder_filter": cpath, "limit": 1, "only_english": "true",
            "limit_parent_folder": "false"}).get("result", [])
    except Exception as e:
        print(f"ERR {d}: {e}", flush=True)
        rev.writerow([d, "", "", "", "", "error", str(e)[:200]])
        state["done"][d] = "error"
        json.dump(state, open(a.state, "w"))
        time.sleep(a.delay)
        continue

    groups = {}
    for r in res:
        cv = r["cv"]
        groups.setdefault(cv.get("id"), {"cv": cv, "files": []})["files"].append(r["filepath"])

    outcome = "no-files"
    for cvid, g in groups.items():
        title = g["cv"].get("title") or ""
        ratio = difflib.SequenceMatcher(None, norm(name), norm(re.sub(r"\(\d{4}\)\s*$", "", title))).ratio() if title else 0
        if not cvid:
            rev.writerow([d, "", "", 0, len(g["files"]), "review", "no ComicVine match"]); outcome = "nomatch"; continue
        if cvid in used_cv:
            rev.writerow([d, cvid, title, f"{ratio:.2f}", len(g["files"]), "skip", "volume already in Kapowarr / used (would move files)"]); outcome = "dup"; continue
        if ratio < a.min_ratio:
            rev.writerow([d, cvid, title, f"{ratio:.2f}", len(g["files"]), "review", "name differs from CV title"]); outcome = "review"; continue
        if a.apply:
            api("POST", "/libraryimport", {"rename_files": "false"},
                [{"filepath": f, "id": cvid} for f in g["files"]])
            used_cv.add(cvid)
            state["used_cv"] = sorted(used_cv)
            rev.writerow([d, cvid, title, f"{ratio:.2f}", len(g["files"]), "imported", ""]); outcome = "imported"
        else:
            rev.writerow([d, cvid, title, f"{ratio:.2f}", len(g["files"]), "would-import", ""]); outcome = "would-import"
            used_cv.add(cvid)  # reserve so dry run shows duplicates too
    print(f"[{time.strftime('%H:%M')}] {name}: {outcome}", flush=True)
    if outcome == "nomatch":
        suspect.append(d)
        if len(suspect) >= STREAK:
            print(f"[{time.strftime('%H:%M')}] {STREAK} no-matches in a row, assuming ComicVine limit; sleeping 65 min", flush=True)
            queue = suspect + queue
            suspect = []
            count -= STREAK
            time.sleep(65 * 60)
            continue
    else:
        for s in suspect:
            state["done"][s] = "nomatch"
        suspect = []
        state["done"][d] = outcome
    json.dump(state, open(a.state, "w"))
    time.sleep(a.delay)
for s in suspect:
    state["done"][s] = "nomatch"
json.dump(state, open(a.state, "w"))
print("finished this run", flush=True)
