#!/usr/bin/env python3
"""Search the harvest master index (look only). Usage: hv_search.py <words>   or   hv_search.py --table <id>"""
import sys, sqlite3, json
DB = '/portainer/Files/AppData/Config/mythic-atd-solo/extras/harvest/_index.sqlite'
con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
if sys.argv[1] == '--table':
    t = con.execute('select id,book,title,page,die,nrows,status from tables where id=?', (int(sys.argv[2]),)).fetchone()
    if not t: print('no such table'); sys.exit(0)
    print(json.dumps(dict(zip(('id', 'book', 'title', 'page', 'die', 'rows', 'status'), t))))
    for lo, hi, text in con.execute('select lo,hi,text from rows where table_id=? order by lo', (t[0],)):
        print(('%d' % lo if lo == hi else '%d-%d' % (lo, hi)) + '\t' + text[:300])
else:
    words = ' '.join('"%s"' % w.replace('"', '') for w in ' '.join(sys.argv[1:]).split() if w.strip('"'))
    q = ("select t.id,t.book,t.title,t.die,t.nrows,t.status from search join tables t on t.id=search.rowid "
         "where search match ? order by (t.status in ('ok','ok-inferred')) desc, rank limit 15")
    rows = con.execute(q, (words,)).fetchall()
    if not rows: print('no tables match')
    for r in rows: print('%d\t%s\t%s\td%s\t%d rows\t%s' % (r[0], r[1][:34], r[2][:50], r[3] or '?', r[4], r[5]))
