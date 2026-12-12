import json,glob,os,re,csv,html
R='/portainer/Files/AppData/Config/mythic-atd-solo'
H=R+'/extras/harvest'; V=H+'/story-engine-cards/v2'
C=V+'/fixed/clean' if glob.glob(V+'/fixed/clean/*_clean.json') else V+'/clean'
O=R+'/processed/story-engine-cards/review2'; os.makedirs(O,exist_ok=True)
rep=[]
def say(s):
    print(s,flush=True); rep.append(s)
say('STEP 1/4 parsed decks in '+C)
rows=[];deckrows=[]
for p in sorted(glob.glob(C+'/*_clean.json')):
    d=json.load(open(p)); n=os.path.basename(p)[:-11]; cs=d['cards']
    low=short=nob=0
    for c in cs:
        lw=False
        for e,v in (c.get('edges') or {}).items():
            if v.get('conf',100)<85:
                lw=True; rows.append([n,c['page'],c['slot'],e,v.get('text'),v.get('conf')])
        low+=lw
        if 'edges<4' in c.get('flags',[]) or len(c.get('edges') or {})<2: short+=1
        if not c.get('back'): nob+=1
    deckrows.append([n,len(cs),d.get('expected'),low,short,nob])
    say(' %s: %d cards, low-conf %d, few-edges %d, no-back %d'%(n,len(cs),low,short,nob))
with open(O+'/1_decks.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(['deck','cards','expected','low_conf_cards','few_edges','no_back']); w.writerows(deckrows)
with open(O+'/2_low_conf_edges.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(['deck','page','slot','edge','text','conf']); w.writerows(rows)
say('STEP 2/4 Lore Fragments + Story-World bridge samples')
samples=[]
for n in ('creative-expansion_lore-fragments','story-world-bridge-expansion'):
    p=C+'/'+n+'_clean.json'
    if os.path.exists(p):
        cs=json.load(open(p))['cards']
        for c in cs[:4]:
            samples.append((n,c['page'],c['slot'],' | '.join('%s: %s'%(e,v.get('text')) for e,v in c.get('edges',{}).items())))
for s in samples: say(' %s p%s s%s -> %s'%s)
say('STEP 3/4 Story Engine booklets vs main guidebook text')
def text_of(d):
    best=''
    for p in glob.glob(d+'/*'):
        if p.endswith(('.md','.txt')) and 'catalog' not in p and (not best or os.path.getsize(p)>os.path.getsize(best)): best=p
    return best
def lines(p):
    t=open(p,errors='ignore').read() if p else ''
    return [re.sub(r'\s+',' ',l).strip().lower() for l in t.split('\n') if len(l.strip())>25]
base={}
base['se']=set(lines(text_of(H+'/0_story-engine-guidebook')))|set(lines(text_of(H+'/the-story-engine-deck-guidebook')))
base['lm']=set(lines(text_of(H+'/0_lore-master-s-deck-guidebook')))
say(' baseline lines: story engine %d, lore master %d'%(len(base['se']),len(base['lm'])))
pat=re.compile(r'(expansion|booster|bridge|deck-of-worlds|taleweaver|9-storytelling|printing)',re.I)
skip=re.compile(r'(premise|motif|stronghold|world-builders|story-engine-cards|^0_|^_the-story)')
out=[]
for d in sorted(glob.glob(H+'/*/')):
    n=os.path.basename(d.rstrip('/'))
    if not pat.search(n) or skip.search(n): continue
    L=lines(text_of(d.rstrip('/'))); b=base['lm'] if 'lore' in n else base['se']
    new=[l for l in L if l not in b]
    say(' %s: %d lines, %d new'%(n,len(L),len(new))); out.append((n,new))
with open(O+'/3_booklet_differences.md','w') as f:
    for n,new in out:
        f.write('\n## %s (%d new lines)\n'%(n,len(new))); f.write('\n'.join('- '+l for l in new[:80])+'\n')
say('STEP 4/4 web page')
def tab(fn,mx=300):
    r=list(csv.reader(open(O+'/'+fn,newline='')))
    return '<table><tr>%s</tr>%s</table>'%(''.join('<th>%s</th>'%html.escape(x) for x in r[0]),''.join('<tr>'+''.join('<td>%s</td>'%html.escape(x) for x in row)+'</tr>' for row in r[1:mx]))
smp=''.join('<tr><td>%s</td><td>p%s s%s</td><td>%s</td></tr>'%tuple(html.escape(str(x)) for x in s) for s in samples)
page='<!doctype html><meta charset=utf-8><title>Story engine review 2</title><style>body{font:15px sans-serif;margin:16px}table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #999;padding:3px 6px;font-size:13px;vertical-align:top}th{background:#eee}pre{white-space:pre-wrap;background:#f4f4f4;padding:8px}</style><h1>Story engine review 2</h1><h2>Parsed decks</h2>%s<h2>Samples: Lore Fragments, Story-World bridge</h2><table>%s</table><h2>Booklet differences (first 120 lines)</h2><pre>%s</pre><h2>Low-confidence edges</h2>%s'%(tab('1_decks.csv'),smp,html.escape('\n'.join(open(O+'/3_booklet_differences.md').read().split('\n')[:120])),tab('2_low_conf_edges.csv'))
sh='/portainer/Files/AppData/Config/hal9000-ops/browser-files/show'
os.makedirs(sh,exist_ok=True); open(sh+'/story-engine-review2.html','w').write(page)
open(O+'/review2_summary.txt','w').write('\n'.join(rep))
say('DONE. Files in '+O)
