"""prowlarr-optimize: per-source hourly search limits, Usenet-first priorities, and tags so Radarr/Sonarr/LazyLibrarian only get sources for their own content.
Usage: python3 prowlarr-optimize.py apply | undo   (backup of everything touched: /portainer/Files/AppData/Config/hal9000-ops/backups/arr-tuning-2026-12-07/prowlarr-backup.json)"""
import sys, json, subprocess, os
B = "/portainer/Files/AppData/Config/hal9000-ops/backups/arr-tuning-2026-12-07/prowlarr-backup.json"
K = subprocess.run(["sudo", "docker", "exec", "prowlarr", "sh", "-c", "grep -o \"<ApiKey>[^<]*\" /config/config.xml | cut -d\">\" -f2"], capture_output=True, text=True).stdout.strip()
def dx(cmd, inp=None):
    return subprocess.run(["sudo", "docker", "exec", "-i", "-e", "K=" + K, "prowlarr", "sh", "-c", cmd], input=inp, capture_output=True, text=True).stdout
def get(p): return json.loads(dx("curl -s -m 100 -H \"X-Api-Key: $K\" http://localhost:9696/api/v1/" + p))
def send(method, p, o):
    return dx("curl -s -m 150 -o /dev/null -w %%{http_code} -X %s -H \"X-Api-Key: $K\" -H \"Content-Type: application/json\" --data-binary @- \"http://localhost:9696/api/v1/%s\"" % (method, p), json.dumps(o))
def put(kind, o): return send("PUT", "%s/%d?forceSave=true" % (kind, o["id"]), o)
if sys.argv[1] == "undo":
    b = json.load(open(B))
    for a in b["applications"]: print("app", a["name"], "restore", put("applications", a))
    for i in b["indexers"]: print("indexer", i["name"], "restore", put("indexer", i))
    sys.exit()
idx = get("indexer"); apps = get("applications")
if not os.path.exists(B): json.dump({"indexers": idx, "applications": apps}, open(B, "w"))
tags = {t["label"]: t["id"] for t in get("tag")}
for n in ("movies", "tv", "books"):
    if n not in tags: tags[n] = json.loads(dx("curl -s -X POST -H \"X-Api-Key: $K\" -H \"Content-Type: application/json\" -d '{\"label\":\"%s\"}' http://localhost:9696/api/v1/tag" % n))["id"]
LIM = {"Nzb.life": 250, "NZBIndex": 60, "The Pirate Bay": 100, "Knabenn": 100, "Internet Archive": 60, "BigFANGroup": 40, "Bangumi Moe": 40, "nekoBT": 40, "NoNaMe Club": 40, "Nyaa.si": 40, "SubsPlease": 40, "RuTor": 40, "MagnetDownload": 30, "ExtraTorrent.st": 40, "TorrentDownload": 20, "Torrent Downloads": 20, "TorrentKitty": 30, "TorrentsCSV": 30, "CrackingPatching": 30, "Torrent9": 30, "EBookBay": 30}
ANIME = ("Bangumi Moe", "nekoBT", "Nyaa.si", "SubsPlease")
for i in idx:
    n = i["name"]; caps = {c["id"] // 1000 * 1000 for c in i.get("capabilities", {}).get("categories", []) if c["id"] < 100000}
    t = {x for x in i["tags"] if x not in tags.values() or x == tags.get("flaresolverr")}
    want = set()
    if 2000 in caps: want.add("movies")
    if 5000 in caps: want.add("tv")
    if 3000 in caps or 7000 in caps: want.add("books")
    if n in ANIME: want = {"tv"}
    if n == "NZBIndex": want = {"movies", "tv", "books"}
    i["tags"] = sorted(t | {tags[w] for w in want})
    for f in i["fields"]:
        if f["name"] == "baseSettings.queryLimit": f["value"] = LIM.get(n, 60)
        if f["name"] == "baseSettings.limitsUnit":
            hr = [o["value"] for o in f.get("selectOptions", []) if o["name"].lower().startswith("hour")]
            f["value"] = hr[0] if hr else 1
    i["priority"] = 1 if n == "Nzb.life" else 2 if n == "NZBIndex" else max(10, i["priority"]) if i["protocol"] == "torrent" else i["priority"]
    print("%-20s prio %-3s limit %-4s/h tags %s -> HTTP %s" % (n, i["priority"], LIM.get(n, 60), sorted(want), put("indexer", i)))
for a in apps:
    a["tags"] = [tags[{"Radarr": "movies", "Sonarr": "tv", "LazyLibrarian": "books"}[a["name"]]]]
    print("app", a["name"], "tags", a["tags"], "HTTP", put("applications", a))
