import json,glob,os,re,collections
R='/portainer/Files/AppData/Config/mythic-atd-solo'
H=R+'/extras/harvest'; V=H+'/story-engine-cards/v2'
C=V+'/fixed/clean'
O=R+'/processed/story-engine-cards/review2'
out=[]
def say(s): print(s,flush=True); out.append(s)
say('STEP 1/2 edge patterns of few-edge cards (design vs defect)')
for p in sorted(glob.glob(C+'/*_clean.json')):
    n=os.path.basename(p)[:-11]; cs=json.load(open(p))['cards']
    pats=collections.Counter(); ex={}
    for c in cs:
        e=c.get('edges') or {}
        if len(e)<4:
            k='+'.join(sorted(e)); pats[k]+=1
            ex.setdefault(k,[]).append((c['page'],c['slot'],{a:b.get('text') for a,b in e.items()}))
    if pats:
        say(' %s:'%n)
        for k,v in pats.most_common(3):
            say('   %-28s %3d  e.g. p%s s%s %s'%(k,v,ex[k][0][0],ex[k][0][1],json.dumps(ex[k][0][2],ensure_ascii=False)[:110]))
            if len(ex[k])>1: say('   %28s      e.g. p%s s%s %s'%('',ex[k][1][0],ex[k][1][1],json.dumps(ex[k][1][2],ensure_ascii=False)[:110]))
say('STEP 2/2 booklet rules digest')
def tx(d):
    best=''
    for p in glob.glob(d+'/*'):
        if p.endswith(('.md','.txt')) and 'catalog' not in p and (not best or os.path.getsize(p)>os.path.getsize(best)): best=p
    return best
def lines(p):
    t=open(p,errors='ignore').read() if p else ''
    return [re.sub(r'\s+',' ',l).strip() for l in t.split('\n') if 40<len(l.strip())<260]
pat=re.compile(r'(expansion|booster|bridge|deck-of-worlds|taleweaver|9-storytelling)',re.I)
skip=re.compile(r'(dungeon-alphabet|quest-fronts|stronghold|motif|premise|^_)')
kw=re.compile(r'\b(shuffle|draw|deal|add (the|these)|replace|instead|swap|use (this|these|the)|set aside|reveal|place|choose|roll)\b',re.I)
seen=collections.Counter()
data=[]
for d in sorted(glob.glob(H+'/*/')):
    n=os.path.basename(d.rstrip('/'))
    if not pat.search(n) or skip.search(n): continue
    L=[l for l in lines(tx(d.rstrip('/'))) if kw.search(l)]
    data.append((n,L)); seen.update(set(l.lower() for l in L))
w=open(O+'/4_booklet_rules_digest.md','w')
for n,L in data:
    L=[l for l in L if seen[l.lower()]<3][:8]
    w.write('\n## %s\n'%n); w.write('\n'.join('- '+l for l in L)+'\n')
    say(' ## %s'%n)
    for l in L[:5]: say('   - '+l[:200])
w.close()
open(O+'/review3_summary.txt','w').write('\n'.join(out))
say('DONE')
