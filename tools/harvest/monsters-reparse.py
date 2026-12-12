"""Re-read one already-harvested book with the Call of Cthulhu / Basic Roleplaying reader, add setting and pictures.
Usage (inside hv-run.sh -w): monsters-reparse.py "/extras/.../Book.pdf" "System name"
Reads extras/harvest/<slug>/pages.txt, writes creatures.json and monsters_report.md, crops pictures."""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import monsters as M, monsters_coc as C, monster_images as MI

pdf, system = sys.argv[1], sys.argv[2]
stem = os.path.splitext(os.path.basename(pdf))[0]
slug = re.sub(r'\W+', '-', stem).strip('-').lower()[:50]
out = os.path.join('/extras/harvest', slug)
parts = re.split(r'=====PAGE (\d+)=====', open(os.path.join(out, 'pages.txt'), errors='ignore').read())
pages = {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}
plist = [pages.get(k, '') for k in range(1, max(pages) + 1)] if pages else []
ents = C.parse(plist, stem, system, 'set for this layout')
setting, snote = M.guess_setting(pdf, {})
for e in ents: e['setting'] = setting; e['setting_source'] = snote
json.dump(ents, open(os.path.join(out, 'creatures.json'), 'w'), indent=1)
open(os.path.join(out, 'monsters_report.md'), 'w').write(M.report(ents, stem, system))
print(slug, '%d entries (weak %d), setting %s' % (len(ents), sum(e['weak'] for e in ents), setting))
try: print('  ' + MI.run(pdf, out, ents))
except Exception as ex: print('  images: failed (%s)' % ex)
