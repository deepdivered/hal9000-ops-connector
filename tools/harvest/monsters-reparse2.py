"""Re-read an already-harvested book with the corrected readers. Usage (hv-run.sh -w): monsters-reparse2.py "/extras/.../Book.pdf" "System" brp|deck [noimages]
Reads extras/harvest/<slug>/pages.txt, writes creatures.json and monsters_report.md, optionally crops pictures."""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import monsters as M, monsters_coc2 as C, monster_images as MI

pdf, system, kind = sys.argv[1], sys.argv[2], sys.argv[3]
stem = os.path.splitext(os.path.basename(pdf))[0]
slug = re.sub(r'\W+', '-', stem).strip('-').lower()[:50]
out = os.path.join('/extras/harvest', slug)
parts = re.split(r'=====PAGE (\d+)=====', open(os.path.join(out, 'pages.txt'), errors='ignore').read())
pages = {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}
plist = [pages.get(k, '') for k in range(1, max(pages) + 1)] if pages else []
ents = (C.parse_brp2 if kind == 'brp' else C.parse_deck)(plist, stem, system, 'set for this layout')
setting, snote = M.guess_setting(pdf, {})
for e in ents: e['setting'] = setting; e['setting_source'] = snote
if os.path.isdir(os.path.join(out, 'monster-images')):
    for f in os.listdir(os.path.join(out, 'monster-images')): os.remove(os.path.join(out, 'monster-images', f))
json.dump(ents, open(os.path.join(out, 'creatures.json'), 'w'), indent=1)
open(os.path.join(out, 'monsters_report.md'), 'w').write(M.report(ents, stem, system))
print(slug, '%d entries (weak %d), setting %s' % (len(ents), sum(e['weak'] for e in ents), setting))
for e in ents[:4] + ents[len(ents) // 2:len(ents) // 2 + 2]:
    print(' ', e['page'], e['name'], '|', str(e['fields'])[:160])
if len(sys.argv) < 5:
    try: print('  ' + MI.run(pdf, out, ents))
    except Exception as ex: print('  images: failed (%s)' % ex)
