"""pdf-pages (doc reader): a small look-only service that reads files on your server for the ops connector.

It reads PDFs page by page, Office and LibreOffice files (Word, PowerPoint, Excel, ODF, RTF), exported Google
Docs/Sheets/Slides, CSV, XML and other plain text, EPUB and HTML, and looks inside archives (zip, 7z, rar, tar).
It can only read, and only under the folders in ROOTS (mounted read-only at their own host paths, so links
between them work). Converted copies live in /cache (a tmpfs) and vanish on restart.
"""
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import pymupdf

ROOTS = [r for r in os.environ.get("ROOTS", "").split(":") if r]
CACHE = os.environ.get("CACHE", "/cache")
# folder names that finding files never looks into (comma separated)
SKIP_DIRS = {d.strip() for d in os.environ.get("SKIP_DIRS", "node_modules,__pycache__").split(",") if d.strip()}
MAX_TEXT = 40000
MAX_MEMBER = 300 * 1024 * 1024      # biggest file taken out of an archive
_office = threading.Lock()          # LibreOffice: one conversion at a time

WORD = {".docx", ".doc", ".odt", ".rtf", ".dotx", ".docm", ".fodt", ".wpd"}
SLIDES = {".pptx", ".ppt", ".odp", ".ppsx", ".pps", ".pptm", ".fodp"}
SHEETS = {".xlsx", ".xls", ".ods", ".xlsm", ".fods"}
TABLES = {".csv", ".tsv"}
PANDOC = {".epub": "epub", ".html": "html", ".htm": "html", ".docx": "docx", ".odt": "odt", ".rtf": "rtf",
          ".fb2": "fb2", ".ipynb": "ipynb", ".tex": "latex", ".rst": "rst", ".org": "org", ".opml": "opml"}
PLAIN = {".txt", ".md", ".markdown", ".xml", ".json", ".yaml", ".yml", ".log", ".ini", ".conf", ".toml", ".svg",
         ".srt", ".vtt", ".nfo", ".opf", ".ncx", ".xhtml", ".css", ".js", ".py", ".sh", ".sql", ".tsv", ".csv"}
GOOGLE = {".gdoc": "Google Doc", ".gsheet": "Google Sheet", ".gslides": "Google Slides", ".gdraw": "Google Drawing",
          ".gform": "Google Form"}
ARCHIVE = {".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".cbz", ".cbr", ".cb7", ".jar", ".iso"}
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
KNOWN = {".pdf"} | WORD | SLIDES | SHEETS | TABLES | set(PANDOC) | PLAIN | set(GOOGLE) | ARCHIVE | IMAGES


class Bad(Exception):
    pass


def ext(p: str) -> str:
    return os.path.splitext(p)[1].lower()


def inside(p: str) -> bool:
    return any(p == r or p.startswith(r.rstrip("/") + "/") for r in ROOTS)


def real(path: str, kinds=None) -> str:
    p = os.path.realpath(path or "")
    if not inside(p):
        raise Bad("path must be under one of: " + ", ".join(ROOTS))
    if not os.path.isfile(p):
        raise Bad("no such file: " + str(path))
    if kinds and ext(p) not in kinds:
        raise Bad(f"this needs one of {', '.join(sorted(kinds))}; got {ext(p) or 'no extension'}")
    return p


def key(p: str, extra: str = "") -> str:
    st = os.stat(p)
    return hashlib.sha1(f"{p}|{st.st_mtime_ns}|{st.st_size}|{extra}".encode()).hexdigest()[:20]


def run(argv, timeout=180, **kw):
    try:
        return subprocess.run(argv, capture_output=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        raise Bad("that took too long to read; the file may be too big or damaged")


def pages(spec: str, total: int, most: int) -> list[int]:
    out = []
    for part in (spec or "1").replace(" ", "").split(","):
        a, _, b = part.partition("-")
        a, b = int(a), int(b or a)
        out += list(range(a, min(b, total) + 1))
    out = [n for n in out if 1 <= n <= total]
    if not out:
        raise Bad(f"no such page: there are {total} (count from 1)")
    return out[:most]


def page_out(text: str, start, **more) -> dict:
    """Long text comes a piece at a time; 'next_start' says where the next piece begins."""
    start = max(0, int(start or 0))
    piece = text[start:start + MAX_TEXT]
    out = {**more, "chars": len(text), "start": start, "text": piece}
    if start + MAX_TEXT < len(text):
        out["next_start"] = start + MAX_TEXT
    return out


# ---- LibreOffice ---------------------------------------------------------------------------------

def office(p: str, to: str) -> str:
    """Convert with LibreOffice (to 'pdf', 'docx', 'pptx' or 'xlsx'); the copy is kept in the cache."""
    d = os.path.join(CACHE, key(p, to))
    want = os.path.join(d, os.path.splitext(os.path.basename(p))[0] + "." + to)
    if os.path.isfile(want):
        return want
    os.makedirs(d, exist_ok=True)
    with _office:
        r = run(["soffice", "--headless", "--norestore", "--nolockcheck", f"-env:UserInstallation=file://{CACHE}/lo-profile",
                 "--convert-to", to, "--outdir", d, p], timeout=240, env={**os.environ, "HOME": CACHE})
    if not os.path.isfile(want):
        shutil.rmtree(d, ignore_errors=True)
        raise Bad("LibreOffice could not open that file" + (": " + r.stderr.decode(errors="replace")[:200] if r.stderr else ""))
    return want


def as_pdf(p: str) -> str:
    e = ext(p)
    if e == ".pdf":
        return p
    if e in WORD | SLIDES | SHEETS | TABLES | {".html", ".htm", ".txt", ".md"}:
        return office(p, "pdf")
    raise Bad("pages as pictures work for PDF, Word, PowerPoint, spreadsheets and their LibreOffice or exported Google forms")


# ---- text ----------------------------------------------------------------------------------------

def read_plain(p: str) -> str:
    raw = open(p, "rb").read(30 * 1024 * 1024)
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def pandoc(p: str, fmt: str) -> str:
    r = run(["pandoc", "-f", fmt, "-t", "gfm", "--wrap=none", p], timeout=120)
    if r.returncode != 0:
        raise Bad("pandoc could not read it: " + r.stderr.decode(errors="replace")[:200])
    return r.stdout.decode("utf-8", errors="replace")


def slides_text(p: str) -> list[dict]:
    from pptx import Presentation
    if ext(p) not in (".pptx", ".ppsx", ".pptm"):
        p = office(p, "pptx")
    out = []
    for i, s in enumerate(Presentation(p).slides, 1):
        bits = []
        for sh in s.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                bits.append(sh.text_frame.text.strip())
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    bits.append(" | ".join(c.text.strip() for c in row.cells))
        notes = s.notes_slide.notes_text_frame.text.strip() if s.has_notes_slide and s.notes_slide.notes_text_frame else ""
        out.append({"slide": i, "text": "\n".join(bits), **({"notes": notes} if notes else {})})
    return out


def sheet_rows(p: str, sheet: str, rows: str) -> dict:
    """One sheet as rows. sheet = its name or number (from 1); rows like '1-200'."""
    e = ext(p)
    first, _, last = (rows or "1-200").partition("-")
    a = max(1, int(first or 1))
    b = min(int(last or a + 199), a + 999)
    if e in TABLES:
        text = read_plain(p)
        try:
            dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if e == ".tsv" else csv.excel
        allrows = list(csv.reader(io.StringIO(text), dialect))
        res = {"sheets": [os.path.basename(p)], "sheet": os.path.basename(p), "rows_total": len(allrows),
               "columns": max((len(r) for r in allrows[:200]), default=0), "from_row": a, "rows": allrows[a - 1:b]}
        if b < len(allrows):
            res["next_rows"] = f"{b + 1}-{b + 200}"
        return res
    import openpyxl
    if e not in (".xlsx", ".xlsm"):
        p = office(p, "xlsx")
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    names = wb.sheetnames
    ws = wb[names[int(sheet or 1) - 1]] if str(sheet or "1").isdigit() and 1 <= int(sheet or 1) <= len(names) else (
        wb[sheet] if sheet in names else None)
    if ws is None:
        raise Bad("no such sheet; the sheets are: " + ", ".join(names))
    out, used = [], 0
    for row in ws.iter_rows(min_row=a, max_row=b, values_only=True):
        cells = ["" if v is None else str(v) for v in row]
        while cells and cells[-1] == "":
            cells.pop()
        out.append(cells)
        used += sum(len(c) for c in cells)
        if used > MAX_TEXT:
            break
    res = {"sheets": names, "sheet": ws.title, "rows_total": ws.max_row, "columns": ws.max_column, "from_row": a, "rows": out,
           "note": "values as last saved (formulas show their results)"}
    if a + len(out) - 1 < (ws.max_row or 0):
        res["next_rows"] = f"{a + len(out)}-{a + len(out) + 199}"
    return res


def text_of(p: str, q: dict) -> dict:
    e, start = ext(p), q.get("start")
    if e == ".pdf":
        doc = pymupdf.open(p)
        try:
            n, out, used = len(doc), [], 0
            for i in pages(q.get("pages"), n, 20):
                t = doc[i - 1].get_text()
                used += len(t)
                out.append({"page": i, "text": t})
                if used > MAX_TEXT:
                    out.append({"note": "stopped: ask for the next pages in another call"})
                    break
            return {"kind": "pdf", "pages": n, "text": out}
        finally:
            doc.close()
    if e in GOOGLE:
        try:
            info = json.loads(read_plain(p))
        except ValueError:
            info = {}
        return {"kind": GOOGLE[e], "note": "This file is only a pointer: the content lives in Google Drive, which this "
                "server tool cannot reach. Open it with the Google Drive, Docs, Sheets or Slides connector using this "
                "link or id. A copy exported to Word, Excel, PowerPoint or PDF can be read here.",
                "link": info.get("url") or info.get("doc_id") or info.get("resource_id") or ""}
    if e in SLIDES:
        sl = slides_text(p)
        pick = pages(q.get("pages") or f"1-{len(sl)}", len(sl), 60)
        return {"kind": "slides", "slides": len(sl), "text": [sl[i - 1] for i in pick]}
    if e in SHEETS:
        return {"kind": "sheet", **sheet_rows(p, q.get("sheet", ""), q.get("rows", ""))}
    if e in TABLES:
        return {"kind": "table", **sheet_rows(p, "", q.get("rows", ""))}
    if e in WORD:
        src = p if e in (".docx", ".odt", ".rtf") else office(p, "docx")
        return page_out(pandoc(src, PANDOC.get(ext(src), "docx")), start, kind="document")
    if e in PANDOC:
        return page_out(pandoc(p, PANDOC[e]), start, kind="document")
    if e in PLAIN:
        return page_out(read_plain(p), start, kind=e.lstrip("."))
    if e in ARCHIVE:
        raise Bad("that is an archive: list it, then read one file inside it by name")
    if e in IMAGES:
        raise Bad("that is a picture: ask for it as an image")
    raw = open(p, "rb").read(4096)      # unknown ending: text if it looks like text
    if b"\x00" in raw:
        raise Bad(f"do not know how to read {e or 'this kind of'} file as text")
    return page_out(read_plain(p), start, kind="text")


# ---- pictures ------------------------------------------------------------------------------------

def jpeg_of(p: str, q: dict) -> bytes:
    dpi = max(50, min(int(q.get("dpi") or 110), 170))
    if ext(p) in IMAGES:
        pix = pymupdf.Pixmap(p)
        if pix.alpha or (pix.colorspace is not None and pix.colorspace.n != 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(pix, 0) if pix.alpha else pix)
        while max(pix.width, pix.height) > 1800:
            pix.shrink(1)
        return pix.tobytes("jpeg", jpg_quality=75)
    doc = pymupdf.open(as_pdf(p))
    try:
        i = pages(q.get("pages"), len(doc), 1)[0]
        return doc[i - 1].get_pixmap(dpi=dpi).tobytes("jpeg", jpg_quality=72)
    finally:
        doc.close()


def info_of(p: str) -> dict:
    e = ext(p)
    out = {"file": p, "kind": e.lstrip("."), "bytes": os.path.getsize(p)}
    if e == ".pdf" or e in WORD | SLIDES:
        doc = pymupdf.open(as_pdf(p))
        try:
            out["pages"] = len(doc)
            out["contents"] = [{"level": l, "title": t, "page": pg} for l, t, pg in doc.get_toc()[:200]]
            out["title"] = (doc.metadata or {}).get("title") or ""
        finally:
            doc.close()
    if e in SHEETS:
        import openpyxl
        wb = openpyxl.load_workbook(p if e in (".xlsx", ".xlsm") else office(p, "xlsx"), read_only=True)
        out["sheets"] = [{"name": ws.title, "rows": ws.max_row, "columns": ws.max_column} for ws in wb.worksheets]
    return out


def search(p: str, words: str) -> dict:
    w = " ".join((words or "").lower().split())
    if not w:
        raise Bad("give the words to look for")
    e = ext(p)
    if e == ".pdf" or e in WORD:
        doc = pymupdf.open(as_pdf(p))
        try:
            hits = [i + 1 for i, pg in enumerate(doc) if w in " ".join(pg.get_text().lower().split())]
            return {"pages": len(doc), "found_on": hits[:200],
                    "note": "page positions counted from 1; scanned pages with no text layer never match"}
        finally:
            doc.close()
    if e in SLIDES:
        sl = slides_text(p)
        return {"slides": len(sl), "found_on": [s["slide"] for s in sl if w in " ".join((s["text"] + " " + s.get("notes", "")).lower().split())]}
    if e in SHEETS:
        import openpyxl
        wb = openpyxl.load_workbook(p if e in (".xlsx", ".xlsm") else office(p, "xlsx"), read_only=True, data_only=True)
        hits = []
        for ws in wb.worksheets:
            for r, row in enumerate(ws.iter_rows(values_only=True), 1):
                if any(v is not None and w in str(v).lower() for v in row):
                    hits.append({"sheet": ws.title, "row": r})
                    if len(hits) >= 200:
                        return {"found": hits, "note": "first 200"}
        return {"found": hits}
    if e in GOOGLE:
        return text_of(p, {})
    if e in ARCHIVE | IMAGES:
        raise Bad("cannot search inside that; for an archive, list it and search one file inside it")
    full = pandoc(p, PANDOC[e]) if e in PANDOC else read_plain(p)
    low, hits, at = full.lower(), [], 0
    while len(hits) < 100 and (at := low.find(w, at)) != -1:
        hits.append({"start": max(0, at - 200), "near": " ".join(full[max(0, at - 80):at + 120].split())})
        at += len(w)
    return {"chars": len(full), "found": hits, "note": "use start with text to read around a hit"}


# ---- archives ------------------------------------------------------------------------------------

def is_rar(p: str) -> bool:
    return ext(p) in (".rar", ".cbr")


def arc_list(p: str) -> list[dict]:
    if is_rar(p):
        r = run(["lsar", "-j", p], timeout=120)
        try:
            items = json.loads(r.stdout.decode("utf-8", errors="replace")).get("lsarContents", [])
        except ValueError:
            raise Bad("could not open that RAR file")
        return [{"name": i.get("XADFileName", ""), "bytes": i.get("XADFileSize", 0)} for i in items if not i.get("XADIsDirectory")]
    r = run(["7z", "l", "-slt", "-ba", "-sccUTF-8", p], timeout=120)
    if r.returncode not in (0, 1):
        raise Bad("could not open that archive (is it password-protected or damaged?)")
    out, cur = [], {}
    for line in r.stdout.decode("utf-8", errors="replace").splitlines() + [""]:
        if not line.strip():
            if cur.get("Path") and cur.get("Attributes", "")[:1] != "D" and cur.get("Folder") != "+":
                out.append({"name": cur["Path"], "bytes": int(cur.get("Size") or 0)})
            cur = {}
        elif " = " in line:
            k, _, v = line.partition(" = ")
            cur[k] = v
    return out


def arc_member(p: str, member: str) -> str:
    """Take one file out of an archive into the cache and return where it is."""
    items = {i["name"]: i for i in arc_list(p)}
    if member not in items:
        close = [n for n in items if member.lower() in n.lower()][:20]
        raise Bad("no such file inside it" + ("; did you mean: " + ", ".join(close) if close else ""))
    if items[member]["bytes"] > MAX_MEMBER:
        raise Bad("that file is too big to take out here")
    d = os.path.join(CACHE, key(p, "member:" + member))
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", os.path.basename(member)) or "file"
    out = os.path.join(d, safe)
    if os.path.isfile(out):
        return out
    os.makedirs(d, exist_ok=True)
    if is_rar(p):
        tmp = os.path.join(d, "x")
        run(["unar", "-q", "-f", "-D", "-o", tmp, p, member], timeout=300)
        got = os.path.realpath(os.path.join(tmp, member))
        if not got.startswith(os.path.realpath(tmp) + "/") or not os.path.isfile(got):
            shutil.rmtree(d, ignore_errors=True)
            raise Bad("could not take that file out of the RAR")
        os.replace(got, out)
        shutil.rmtree(tmp, ignore_errors=True)
        return out
    with open(out, "wb") as f:
        try:
            r = subprocess.run(["7z", "x", "-so", "-sccUTF-8", p, member], stdout=f, stderr=subprocess.PIPE, timeout=300)
        except subprocess.TimeoutExpired:
            r = None
    if r is None or r.returncode != 0 or not os.path.getsize(out):
        shutil.rmtree(d, ignore_errors=True)
        raise Bad("could not take that file out (is the archive password-protected?)")
    return out


def target(q: dict, kinds=None) -> str:
    """The file to read: the path itself, or one file inside an archive when 'member' is given."""
    p = real(q.get("path", ""))
    if q.get("member"):
        if ext(p) not in ARCHIVE:
            raise Bad("member only works with an archive")
        p = arc_member(p, q["member"])
    if kinds and ext(p) not in kinds:
        raise Bad(f"this needs one of {', '.join(sorted(kinds))}")
    return p


# ---- finding -------------------------------------------------------------------------------------

def find(name: str, kinds) -> dict:
    words = [w for w in (name or "").lower().split() if w]
    if not words:
        raise Bad("give part of the file name")
    hits, seen = [], 0
    for root in ROOTS:
        for d, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS]
            for f in files:
                seen += 1
                if ext(f) in kinds and all(w in (d + "/" + f).lower() for w in words):
                    hits.append(os.path.join(d, f))
                    if len(hits) >= 60:
                        return {"found": hits, "note": "first 60; add a word to narrow it"}
    return {"found": sorted(hits), "files_looked_at": seen}


def handle(q: dict):
    op = q.get("op", "")
    if op == "find":
        kinds = {".pdf"} if q.get("kind") == "pdf" else (KNOWN if q.get("kind") == "all" else KNOWN - IMAGES)
        return "json", find(q.get("name", ""), kinds)
    if op == "list":
        items = arc_list(real(q.get("path", ""), ARCHIVE))
        words = [w for w in (q.get("name") or "").lower().split() if w]
        shown = [i for i in items if all(w in i["name"].lower() for w in words)]
        return "json", {"files": len(items), "shown": shown[:300], **({"note": "first 300; give words to narrow it"} if len(shown) > 300 else {})}
    p = target(q, {".pdf"} if q.get("pdf_only") else None)
    if op == "info":
        return "json", info_of(p)
    if op == "search":
        return "json", search(p, q.get("q", ""))
    if op == "text":
        return "json", text_of(p, q)
    if op == "jpeg":
        return "jpeg", jpeg_of(p, q)
    raise Bad("op must be find, list, info, search, text or jpeg")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/health":
            return self._send(200, "application/json", b'{"ok":true}')
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            kind, body = handle(q)
            if kind == "json":
                return self._send(200, "application/json", json.dumps(body, default=str).encode())
            return self._send(200, "image/jpeg", body)
        except (Bad, ValueError) as e:
            return self._send(400, "application/json", json.dumps({"error": str(e)}).encode())
        except Exception as e:  # a broken file must not take the service down
            return self._send(500, "application/json", json.dumps({"error": f"could not read it ({e.__class__.__name__})"}).encode())

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    os.makedirs(CACHE, exist_ok=True)
    print("pdf-pages (doc reader) listening on 8090; roots:", ROOTS, flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8090), H).serve_forever()
