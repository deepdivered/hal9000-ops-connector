"""Makes sample files, reads them back, and checks that nothing outside ROOTS can be read. Run inside the image (see README.md)."""
import os
import subprocess
import tempfile
import zipfile

base = tempfile.mkdtemp()
root = os.path.join(base, "library")
os.makedirs(root)
os.environ.update(ROOTS=root, CACHE=os.path.join(base, "cache"), HOME=base)

import docx  # noqa: E402
import openpyxl  # noqa: E402
import pptx  # noqa: E402
import pymupdf  # noqa: E402
import server  # noqa: E402

failed = 0


def check(name, ok):
    global failed
    failed += not ok
    print("PASS" if ok else "FAIL", name)


def ask(**q):
    return server.handle(q)[1]


def refused(**q):
    try:
        ask(**q)
        return False
    except server.Bad:
        return True


P = lambda n: os.path.join(root, n)  # noqa: E731
d = pymupdf.open()
for word in ("apple", "banana"):
    d.new_page().insert_text((72, 72), f"page about {word}")
d.save(P("fruit book.pdf"))
w = docx.Document()
w.add_heading("Garden notes")
w.add_paragraph("plant the tomatoes")
w.save(P("notes.docx"))
s = pptx.Presentation()
s.slides.add_slide(s.slide_layouts[0]).shapes.title.text = "Slide hello"
s.save(P("talk.pptx"))
x = openpyxl.Workbook()
x.active.append(["item", "price"])
x.active.append(["seed", 4])
x.save(P("prices.xlsx"))
open(P("plain.csv"), "w").write("a,b\n1,2\n")
with zipfile.ZipFile(P("pack.zip"), "w") as z:
    z.writestr("inner/readme.txt", "zip hello")
subprocess.run(["tar", "-cf", P("pack.tar"), "-C", root, "plain.csv"], check=True)
outside = os.path.join(base, "secret.txt")
open(outside, "w").write("no")
os.symlink(outside, P("link.txt"))

check("find by name", ask(op="find", name="fruit", kind="pdf")["found"] == [P("fruit book.pdf")])
check("pdf search", ask(op="search", path=P("fruit book.pdf"), q="banana")["found_on"] == [2])
check("pdf text", "apple" in ask(op="text", path=P("fruit book.pdf"), pages="1")["text"][0]["text"])
check("pdf picture", ask(op="jpeg", path=P("fruit book.pdf"), pages="1")[:2] == b"\xff\xd8")
check("word text", "tomatoes" in ask(op="text", path=P("notes.docx"))["text"])
check("word picture (LibreOffice)", ask(op="jpeg", path=P("notes.docx"), pages="1")[:2] == b"\xff\xd8")
check("slides text", "Slide hello" in ask(op="text", path=P("talk.pptx"))["text"][0]["text"])
check("sheet rows", ask(op="text", path=P("prices.xlsx"))["rows"][1] == ["seed", "4"])
check("csv rows", ask(op="text", path=P("plain.csv"))["rows"][1] == ["1", "2"])
check("zip list", ask(op="list", path=P("pack.zip"))["shown"][0]["name"] == "inner/readme.txt")
check("file inside a zip", ask(op="text", path=P("pack.zip"), member="inner/readme.txt")["text"] == "zip hello")
check("tar list", ask(op="list", path=P("pack.tar"))["files"] == 1)
check("outside path refused", refused(op="text", path=outside))
check("../ refused", refused(op="text", path=root + "/../secret.txt"))
check("link to outside refused", refused(op="text", path=P("link.txt")))
raise SystemExit(1 if failed else 0)
