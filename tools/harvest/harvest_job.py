#!/usr/bin/env python3
"""Harvest job (runs inside the harvest-ocr container; started by hv.sh / the hal9000 connector's harvest_start tool).
Takes a folder under the books root (or a .txt list of PDF paths), skips books already harvested, and harvests the
rest in this order: books whose pages already carry text first (fast), books that need OCR last (slow), short books
before long ones within each group. Then finds tables in the new books and, unless told not to, rebuilds the master
index. Progress is written to _job_status.json after every book so it can be read without a tap.
Usage: python harvest_job.py <target> [redo] [noindex] [monsters]"""
import sys, os, json, time, re, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = os.environ.get('HARVEST_OUT', '/out')
ROOT = os.environ.get('BOOKS_ROOT', '/extras')
PER_BOOK_SECONDS = 3600


def status(**kw):
    kw['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
    tmp = os.path.join(OUT, '_job_status.json.tmp')
    json.dump(kw, open(tmp, 'w')); os.replace(tmp, os.path.join(OUT, '_job_status.json'))


def slug_of(pdf):
    stem = os.path.splitext(os.path.basename(pdf))[0]
    return re.sub(r'\W+', '-', stem).strip('-').lower()[:50]


def ocr_share(pdf):
    """Share of sampled pages with no text layer (0 = all text, 1 = all scanned), and the page count."""
    try:
        import fitz
        d = fitz.open(pdf); n = len(d)
        if not n: return 1.0, 0
        idx = sorted(set(int(i * (n - 1) / 7) for i in range(8))) if n > 8 else list(range(n))
        need = sum(1 for i in idx if len(d[i].get_text().strip()) < 40)
        return need / len(idx), n
    except Exception:
        return 1.0, 0


def main():
    target, flags = sys.argv[1], set(sys.argv[2:])
    full = os.path.join(ROOT, target)
    if target.endswith('.txt') and os.path.isfile(full):
        pdfs = [os.path.join(ROOT, l.strip()) for l in open(full) if l.strip()]
    else:
        pdfs = [os.path.join(r, x) for r, _, f in os.walk(full) for x in f if x.lower().endswith('.pdf')]
    seen, todo, already = set(), [], 0
    for p in sorted(pdfs):
        s = slug_of(p)
        if s in seen: continue
        seen.add(s)
        if 'redo' not in flags and os.path.exists(os.path.join(OUT, s, 'pages.txt')):
            already += 1; continue
        todo.append(p)
    status(state='sorting', target=target, total=len(todo), done=0, already_harvested=already)
    info = sorted(((ocr_share(p), p) for p in todo), key=lambda x: (round(x[0][0], 1), x[0][1]))
    with open(os.path.join(OUT, '_job_order.tsv'), 'w') as f:
        f.write('order\tneeds_ocr_share\tpages\tbook\n')
        for i, ((share, n), p) in enumerate(info, 1): f.write('%d\t%.2f\t%d\t%s\n' % (i, share, n, os.path.relpath(p, ROOT)))
    text_first = sum(1 for (share, _), _p in info if share < 0.5)
    done, failed = 0, []
    for (share, n), p in info:
        status(state='harvesting', target=target, total=len(info), done=done, failed=len(failed), already_harvested=already,
               text_books=text_first, ocr_books=len(info) - text_first, current=os.path.basename(p), current_needs_ocr=round(share, 2), current_pages=n)
        cmd = [sys.executable, os.path.join(HERE, 'harvest.py')] + (['--monsters'] if 'monsters' in flags else []) + [p]
        try:
            r = subprocess.run(cmd, timeout=PER_BOOK_SECONDS, capture_output=True, text=True, env=dict(os.environ, HARVEST_OUT=OUT))
            print('\n'.join(l for l in (r.stdout + r.stderr).splitlines() if 'Warning' not in l and 'warnings.warn' not in l), flush=True)
            if r.returncode: failed.append(os.path.basename(p)); print('FAIL', p, flush=True)
        except subprocess.TimeoutExpired:
            failed.append(os.path.basename(p)); print('FAIL (took over an hour)', p, flush=True)
        done += 1
    status(state='finding tables', target=target, total=len(info), done=done, failed=len(failed), already_harvested=already)
    r = subprocess.run([sys.executable, os.path.join(HERE, 'tables2.py'), OUT], capture_output=True, text=True)
    print(r.stdout.strip(), r.stderr.strip()[-300:], flush=True)
    status(state='checking tables with profiles', target=target, total=len(info), done=done, failed=len(failed), already_harvested=already)
    r = subprocess.run([sys.executable, os.path.join(HERE, 'tables4.py'), OUT, ROOT] + ['%s=%s' % (slug_of(p), os.path.relpath(p, ROOT)) for _, p in info], capture_output=True, text=True, env=dict(os.environ, NOINDEX='1'))
    print(r.stdout.strip()[-600:], r.stderr.strip()[-300:], flush=True)
    if 'nodocling' not in flags:
        status(state='tables done, Docling step next', target=target, total=len(info), done=done, failed=len(failed), failed_books=failed[:30], already_harvested=already)
        print('Docling step, re-apply and index continue in hv_after.py', flush=True); return
    idx = ''
    if 'noindex' not in flags:
        status(state='building master index', target=target, total=len(info), done=done, failed=len(failed), already_harvested=already)
        r = subprocess.run([sys.executable, os.path.join(HERE, 'tables3.py'), 'index', OUT], capture_output=True, text=True)
        idx = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else 'index failed: ' + r.stderr.strip()[-200:]
        print(idx, flush=True)
    status(state='done', target=target, total=len(info), done=done, failed=len(failed), failed_books=failed[:30],
           already_harvested=already, master_index=idx or 'not built (switched off)')
    print('DONE', flush=True)


if __name__ == '__main__':
    main()
