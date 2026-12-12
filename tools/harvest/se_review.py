import json,glob,os,re,csv
R='/portainer/Files/AppData/Config/mythic-atd-solo'
H=R+'/extras/harvest'; P=R+'/processed/story-engine-cards'; O=P+'/review'
os.makedirs(O,exist_ok=True)
rep=[]
def say(s):
    print(s,flush=True); rep.append(s)
def load(p):
    d=json.load(open(p)); return d if isinstance(d,list) else d.get('cards',[])
def minconf(c):
    v=[x.get('conf',0) for x in c.get('cues',[]) if isinstance(x,dict)]
    return min(v) if v else -1
say('STEP 1/4 Story-World bridge')
sw=load(P+'/lore-master_story_world.json')
fb=[i for i,c in enumerate(sw) if 'old-text-fallback' in c.get('flags',[])]
say(' cards %d, old-text fallback %d, real cues %d'%(len(sw),len(fb),len(sw)-len(fb)))
with open(O+'/1_story_world_bridge.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(['idx','front','back','top','center','bottom','cue_text','fallback'])
    for i,c in enumerate(sw):
        wd=c.get('words',{}) or {}
        w.writerow([i,c.get('front'),c.get('back'),wd.get('top'),wd.get('center'),wd.get('bottom'),' | '.join(x.get('text','') for x in c.get('cues',[])),i in fb])
say('STEP 2/4 Lore Fragments (raw HQ file)')
lf=H+'/story-engine-cards/creative-expansion_lore-fragments_hq-cards.json'
try:
    L=load(lf); say(' cards %d; fields %s'%(len(L),sorted(L[0].keys()) if L else []))
    cf=[minconf(c) for c in L]
    say(' cue conf <70: %d, no cues: %d'%(sum(1 for x in cf if 0<=x<70),sum(1 for x in cf if x<0)))
    for c in L[:3]: say(' sample: '+json.dumps(c,ensure_ascii=False)[:300])
    json.dump(L,open(O+'/2_lore_fragments_raw_preview.json','w'),indent=1)
except Exception as e: say(' could not read: '+repr(e))
say('STEP 3/4 Low-confidence cards')
rows=[]
srcs=sorted(glob.glob(P+'/*.json'))+[p for p in sorted(glob.glob(H+'/story-engine-cards/*_hq-cards.json')) if 'lore-masters' not in p]
for p in srcs:
    n=os.path.basename(p)
    try: cs=load(p)
    except Exception: say(' %s unreadable'%n); continue
    low=0
    for i,c in enumerate(cs):
        m=minconf(c); wd=c.get('words',{}) or {}
        empty=not any(wd.get(k) for k in ('top','center','bottom')) if isinstance(wd,dict) else True
        why=[]
        if 0<=m<75: why.append('cue conf %d'%m)
        if m<0: why.append('no cues')
        if empty: why.append('short/no words')
        if why:
            low+=1; rows.append([n,i,c.get('label'),c.get('type'),'; '.join(why),json.dumps(wd,ensure_ascii=False)[:200]])
    say(' %s: %d cards, %d flagged'%(n,len(cs),low))
with open(O+'/3_low_confidence.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(['file','idx','label','type','why','words']); w.writerows(rows)
say(' total flagged %d'%len(rows))
say('STEP 4/4 Booklet differences vs main/Lore Master guidebook text')
def text_of(d):
    best=''
    for p in glob.glob(d+'/*'):
        if p.endswith(('.md','.txt')) and 'catalog' not in p and (not best or os.path.getsize(p)>os.path.getsize(best)): best=p
    return best
def lines(p):
    t=open(p,errors='ignore').read() if p else ''
    return [re.sub(r'\s+',' ',l).strip().lower() for l in t.split('\n') if len(l.strip())>25]
base=set()
for d in glob.glob(H+'/*story-engine*main*')+glob.glob(H+'/0_lore*'): base|=set(lines(text_of(d)))
say(' baseline lines %d'%len(base))
pat=re.compile(r'(expansion|booster|premise|guidebook|taleweaver|story-engine)',re.I)
out=[]
for d in sorted(glob.glob(H+'/*/')):
    n=os.path.basename(d.rstrip('/'))
    if not pat.search(n) or n=='story-engine-cards': continue
    t=text_of(d.rstrip('/')); L=lines(t); new=[l for l in L if l not in base]
    say(' %s: %s, %d lines, %d not in baseline'%(n,os.path.basename(t) or 'NO TEXT FILE',len(L),len(new)))
    out.append((n,new))
with open(O+'/4_booklet_differences.md','w') as f:
    for n,new in out:
        f.write('\n## %s (%d lines)\n'%(n,len(new))); f.write('\n'.join('- '+l for l in new[:60])+'\n')
open(O+'/review_summary.txt','w').write('\n'.join(rep))
say('DONE. Files in '+O)
