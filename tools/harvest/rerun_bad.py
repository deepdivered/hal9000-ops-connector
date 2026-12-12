"""Rerun the table step (new profiles, scores, numbered CSVs, title/continuation repair) only on books that need it:
books with no tables4.json yet, or with partial tables, check flags or fragment titles. Run inside the harvest-ocr image:
  python rerun_bad.py   (needs /extras mounted rw, /t = tools/harvest)"""
import os, re, json, glob, subprocess, sys, tarfile
H = '/extras/harvest'
sel = []
for f in sorted(glob.glob(H + '/*/tables2.json')):
    d = os.path.dirname(f); b = os.path.basename(d); p = d + '/tables4.json'
    if not os.path.exists(p): sel.append(b); continue
    T = json.load(open(p))
    if not T: continue
    n = len(T)
    part = sum(t['status'] == 'partial' for t in T)
    chk = sum(1 for t in T for fl in t.get('flags', []) if fl.startswith('check:'))
    frag = sum(1 for t in T if re.sub(r'^\s*d\d+\s+', '', t['title'].strip(), flags=re.I)[:1].islower())
    if part + chk + frag >= max(2, 0.1 * n): sel.append(b)
open(H + '/_rerun_list.txt', 'w').write('\n'.join(sel) + '\n')
print('selected', len(sel), flush=True)
with tarfile.open(H + '/_tables4_backup_before_rerun.tgz', 'w:gz') as tf:
    for b in sel:
        for fn in ('tables4.json', 'catalog4.md', 'tables4.csv'):
            p = '%s/%s/%s' % (H, b, fn)
            if os.path.exists(p): tf.add(p, arcname='%s/%s' % (b, fn))
env = dict(os.environ, ONLY=H + '/_rerun_list.txt', NOINDEX='1')
r = subprocess.run([sys.executable, '-W', 'ignore', '/t/tables4.py', H, '/extras', 'all'], env=env)
print('tables4 exit', r.returncode, flush=True)
r = subprocess.run([sys.executable, '-W', 'ignore', '/t/tables3.py', 'index', H])
print('index exit', r.returncode, flush=True)
