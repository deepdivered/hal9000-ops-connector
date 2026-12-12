import sys, os, re, subprocess, tempfile, shutil
import fitz
pdf = sys.argv[1]; rot = int(sys.argv[2]) if len(sys.argv) > 2 else 90
stem = os.path.splitext(os.path.basename(pdf))[0]
out = os.path.join('/extras/harvest', re.sub(r'\W+', '-', stem).strip('-').lower()[:50])
d = fitz.open(pdf); parts = []; tmp = tempfile.mkdtemp()
for i, pg in enumerate(d, 1):
    pix = pg.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72).prerotate(rot))
    f = os.path.join(tmp, 'p.png'); pix.save(f)
    t = subprocess.run(['tesseract', f, '-', '--psm', '4', '-l', 'eng'], capture_output=True, text=True).stdout
    parts.append('=====PAGE %d=====\n%s\n' % (i, t))
shutil.rmtree(tmp)
b = os.path.join(out, 'pages.txt.pre-rotate')
if not os.path.exists(b): shutil.copy(os.path.join(out, 'pages.txt'), b)
open(os.path.join(out, 'pages.txt'), 'w').write(''.join(parts))
print('pages re-read', len(parts))
