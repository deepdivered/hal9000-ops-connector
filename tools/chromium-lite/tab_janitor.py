"""Close abandoned browser tabs. Run inside the chromium container every 10 min:
docker exec -i hal9000-ops-chromium-1 python3 - < tab_janitor.py
A web tab whose address and title have not changed for IDLE_SECONDS (default 2 h) is closed.
Never closes the last tab; never touches chrome:// or extension pages."""
import json, os, time, urllib.request
BASE = os.environ.get('CDP', 'http://127.0.0.1:9222')
IDLE = int(os.environ.get('IDLE_SECONDS', '7200'))
ST = os.environ.get('STATE', '/tmp/tab_janitor.json')


def get(path):
    return json.load(urllib.request.urlopen(BASE + path, timeout=5))


now = time.time()
try:
    st = json.load(open(ST))
except Exception:
    st = {}
tabs = [t for t in get('/json/list') if t.get('type') == 'page']
web = [t for t in tabs if t.get('url', '').startswith(('http://', 'https://'))]
new = {}
for t in tabs:
    sig = t.get('url', '') + '|' + t.get('title', '')
    old = st.get(t['id'])
    new[t['id']] = old if old and old['sig'] == sig else {'sig': sig, 'since': now}
closed = []
for t in sorted(web, key=lambda x: new[x['id']]['since']):
    if len(tabs) - len(closed) <= 1:
        break
    if now - new[t['id']]['since'] >= IDLE:
        urllib.request.urlopen(BASE + '/json/close/' + t['id'], timeout=5).read()
        closed.append(t)
        new.pop(t['id'], None)
json.dump(new, open(ST, 'w'))
for t in closed:
    print(time.strftime('%F %T'), 'closed', t.get('url', '')[:100], '|', t.get('title', '')[:50])
