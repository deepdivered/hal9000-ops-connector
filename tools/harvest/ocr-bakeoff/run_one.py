#!/usr/bin/env python3
"""Run ONE tool on ONE page and append seconds and peak memory to results.csv.
Usage (inside the matching image, see run_one.sh):
  python run_one.py TOOL FILE.pdf PAGE [--out out] [--csv results.csv] [--note text]
TOOL: pdfplumber | pymupdf | camelot | ocrmypdf | marker | docling      PAGE is 1-based.
Seconds = tool time only (single-page PDF already cut, imports done first). Peak MB = highest memory of this
process or its child (marker, docling and ocrmypdf run as child processes).
"""
import argparse, csv, os, resource, subprocess, sys, tempfile, time, datetime
import pymupdf

ap = argparse.ArgumentParser()
ap.add_argument("tool"); ap.add_argument("file"); ap.add_argument("page", type=int)
ap.add_argument("--out", default="out"); ap.add_argument("--csv", default="results.csv"); ap.add_argument("--note", default="")
a = ap.parse_args()

stem = os.path.splitext(os.path.basename(a.file))[0]
odir = os.path.join(a.out, a.tool); os.makedirs(odir, exist_ok=True)
tmp = tempfile.mkdtemp(prefix="run_one_")
one = os.path.join(tmp, f"{stem}_p{a.page}.pdf")
src = pymupdf.open(a.file)
if not 1 <= a.page <= len(src):
    sys.exit(f"page {a.page} is outside 1..{len(src)}")
src.select([a.page - 1]); src.save(one); src.close()
base = os.path.join(odir, f"{stem}_p{a.page}")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-400:])


def t_pdfplumber():
    import pdfplumber
    with pdfplumber.open(one) as p:
        pg = p.pages[0]
        t = pg.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"})
        w = len(pg.extract_words())
    open(base + ".txt", "w").write(repr(t)); return f"words={w} tables={len(t)}"


def t_pymupdf():
    d = pymupdf.open(one); tabs = d[0].find_tables(strategy="text")
    open(base + ".txt", "w").write(d[0].get_text() + "\n" + repr([t.extract() for t in tabs.tables]))
    return f"tables={len(tabs.tables)}"


def t_camelot():
    import camelot
    t = camelot.read_pdf(one, flavor="stream")
    open(base + ".txt", "w").write("\n\n".join(x.df.to_csv(index=False) for x in t)); return f"tables={t.n}"


def t_ocrmypdf():
    run(["ocrmypdf", "--rotate-pages", "--deskew", "--force-ocr", "--sidecar", base + ".txt", one, base + ".pdf"]); return "sidecar text written"


def t_marker():
    run(["marker_single", one, "--mode", "fast", "--output_dir", odir]); return "markdown written"


def t_docling():
    run(["docling", one, "--no-ocr", "--table-mode", "accurate", "--to", "md", "--output", odir]); return "markdown written"


fn = {"pdfplumber": t_pdfplumber, "pymupdf": t_pymupdf, "camelot": t_camelot, "ocrmypdf": t_ocrmypdf, "marker": t_marker, "docling": t_docling}[a.tool]
t0 = time.perf_counter(); status = "ok"; info = ""
try:
    info = fn()
except Exception as e:
    status = "error"; info = str(e).replace("\n", " ")[:300]
secs = time.perf_counter() - t0
peak = max(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss) / 1024
new = not os.path.exists(a.csv)
with open(a.csv, "a", newline="") as fh:
    w = csv.writer(fh)
    if new:
        w.writerow(["timestamp_utc", "tool", "file", "page", "seconds", "peak_mb", "status", "info", "note"])
    w.writerow([datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), a.tool, os.path.basename(a.file), a.page, round(secs, 2), round(peak), status, info, a.note])
print(f"{a.tool} {stem} p{a.page}: {secs:.2f}s peak {peak:.0f} MB {status} {info}")
subprocess.run(["rm", "-rf", tmp])
