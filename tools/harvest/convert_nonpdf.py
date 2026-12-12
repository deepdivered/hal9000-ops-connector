#!/usr/bin/env python3
"""Convert non-PDF sources (epub, docx, xlsx) to pages.txt for the table finder. No OCR, stdlib only.
Usage: python3 convert_nonpdf.py <harvest folder> <slug>=<path> ...   (slug must end in -epub, -docx or -xlsx)"""
import zipfile, re, os, html, sys


def strip(x):
    x = re.sub(r'(?is)<(script|style|head).*?</\1>', '', x)
    x = re.sub(r'(?i)</t[dh]>', '\t', x)
    x = re.sub(r'(?i)<br\s*/?>|</(p|div|li|tr|h\d)>', '\n', x)
    return html.unescape(re.sub(r'<[^>]+>', '', x))


def epub(p):
    z = zipfile.ZipFile(p)
    opf = [n for n in z.namelist() if n.endswith('.opf')][0]
    o = z.read(opf).decode('utf8', 'replace'); base = os.path.dirname(opf)
    man = {}
    for item in re.findall(r'<item\b[^>]*>', o):
        i = re.search(r'\bid="([^"]+)"', item); h = re.search(r'\bhref="([^"]+)"', item)
        if i and h: man[i.group(1)] = h.group(1)
    out = []
    for i in re.findall(r'<itemref[^>]*idref="([^"]+)"', o):
        if i in man:
            n = os.path.normpath(os.path.join(base, man[i])).replace('\\', '/')
            try: out.append(strip(z.read(n).decode('utf8', 'replace')))
            except KeyError: pass
    return out


def docx(p):
    x = zipfile.ZipFile(p).read('word/document.xml').decode('utf8')
    x = re.sub(r'</w:p>', '\n', x); x = re.sub(r'<w:tab/>|</w:tc>', '\t', x)
    return [html.unescape(re.sub(r'<[^>]+>', '', x))]


def xlsx(p):
    z = zipfile.ZipFile(p); n = z.namelist()
    ss = []
    if 'xl/sharedStrings.xml' in n:
        ss = [html.unescape(re.sub(r'<[^>]+>', '', s)) for s in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf8'), re.S)]
    names = re.findall(r'<sheet [^>]*name="([^"]+)"', z.read('xl/workbook.xml').decode('utf8'))
    sheets = sorted([x for x in n if re.match(r'xl/worksheets/sheet\d+\.xml$', x)], key=lambda s: int(re.findall(r'\d+', s)[-1]))
    out = []
    for k, f in enumerate(sheets):
        rows = [html.unescape(names[k]) if k < len(names) else f]
        for r in re.findall(r'<row[^>]*>(.*?)</row>', z.read(f).decode('utf8'), re.S):
            cells = []
            for attrs, body in re.findall(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
                v = re.search(r'<v>(.*?)</v>', body or ''); t = re.search(r'<t[^>]*>(.*?)</t>', body or '', re.S)
                if 't="s"' in attrs and v: cells.append(ss[int(v.group(1))])
                elif t: cells.append(html.unescape(t.group(1)))
                elif v: cells.append(v.group(1))
            if any(c.strip() for c in cells): rows.append('\t'.join(c.strip() for c in cells))
        out.append('\n'.join(rows))
    return out


if __name__ == '__main__':
    H = sys.argv[1]
    for a in sys.argv[2:]:
        slug, p = a.split('=', 1)
        try:
            pages = {'epub': epub, 'docx': docx, 'xlsx': xlsx}[slug.rsplit('-', 1)[1]](p)
            os.makedirs(os.path.join(H, slug), exist_ok=True)
            txt = ''.join('=====PAGE %d=====\n%s\n' % (i + 1, re.sub(r'\n\s*\n+', '\n\n', pg)) for i, pg in enumerate(pages))
            open(os.path.join(H, slug, 'pages.txt'), 'w').write(txt)
            print(slug, 'parts', len(pages), 'chars', len(txt))
        except Exception as e:
            print(slug, 'FAILED', repr(e))
