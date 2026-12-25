#!/usr/bin/env python3
"""Remove suggestion-plugin placeholders from Jellyfin collections.
Reads the DB read-only; removes through Jellyfin's API. Files are never touched.
Usage: clean-collections.py [--apply]   (default is a dry run)
Restore: clean-collections.py --restore BACKUP.json
Key is in ./api-key (root only)."""
import json, os, sqlite3, sys, time, urllib.request
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__))
DB = '/portainer/Files/AppData/Config/Jellyfin/data/data/jellyfin.db'
BK = '/portainer/Files/AppData/Config/hal9000-ops/backups'
URL = 'http://127.0.0.1:8096'
PREFIXES = ('/config/data/plugins/LocalRecs/virtual-libraries/',
            '/config/data/plugins/Jellyfin.Plugin.JellyNext/jellynext-virtual/')

def rows():
    c = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=30)
    try:
        return c.execute("""select p.Id,p.Name,b.Id,b.Name,b.Path from LinkedChildren l
          join BaseItems p on p.Id=l.ParentId join BaseItems b on b.Id=l.ChildId
          where p.Type='MediaBrowser.Controller.Entities.Movies.BoxSet'""").fetchall()
    finally:
        c.close()

def call(method, cid, ids):
    key = open(os.path.join(HERE, 'api-key')).read().strip()
    q = ','.join(i.replace('-', '') for i in ids)
    r = urllib.request.Request(f"{URL}/Collections/{cid.replace('-', '')}/Items?ids={q}", method=method,
                               headers={'Authorization': f'MediaBrowser Token="{key}"'})
    urllib.request.urlopen(r, timeout=60).read()

def bad_rows():
    return [r for r in rows() if (r[4] or '').startswith(PREFIXES)]

def main():
    if sys.argv[1:2] == ['--restore']:
        d = defaultdict(list)
        for r in json.load(open(sys.argv[2])): d[r[0]].append(r[2])
        for cid, ids in d.items(): call('POST', cid, ids)
        print('restored', sum(map(len, d.values()))); return
    allr = rows(); bad = [r for r in allr if (r[4] or '').startswith(PREFIXES)]
    real = defaultdict(int)
    for r in allr: real[r[0]] += not (r[4] or '').startswith(PREFIXES)
    d = defaultdict(list); names = {}
    for r in bad: d[r[0]].append(r[2]); names[r[0]] = r[1]
    print(time.strftime('%F %T'), f'{len(bad)} placeholders in {len(d)} collections')
    print('would have 0 real movies left:', sorted(names[c] for c in d if real[c] == 0))
    if '--apply' not in sys.argv or not bad: return
    f = f"{BK}/jellyfin-collections-{time.strftime('%Y%m%d-%H%M%S')}.json"
    with open(f, 'w') as o: json.dump(bad, o, indent=1)
    print('backup', f)
    for cid, ids in d.items(): call('DELETE', cid, ids)
    time.sleep(3); left = len(bad_rows())
    print('left after cleanup:', left)
    sys.exit(1 if left else 0)
main()
