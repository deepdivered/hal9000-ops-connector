import csv,html,os
O='/portainer/Files/AppData/Config/mythic-atd-solo/processed/story-engine-cards/review'
def table(fn,maxrows=400):
    r=list(csv.reader(open(O+'/'+fn,newline='')))
    h=''.join('<th>%s</th>'%html.escape(x) for x in r[0])
    b=''.join('<tr>'+''.join('<td>%s</td>'%html.escape(x) for x in row)+'</tr>' for row in r[1:maxrows])
    return '<table><tr>%s</tr>%s</table>'%(h,b)
summ=html.escape(open(O+'/review_summary.txt').read().split('STEP 4')[0])
md=html.escape(open(O+'/4_booklet_differences.md').read()[:6000])
page='''<!doctype html><meta charset=utf-8><title>Story engine review</title>
<style>body{font:15px sans-serif;margin:16px;background:#fff;color:#111}table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #999;padding:3px 6px;font-size:13px;vertical-align:top}th{background:#eee;position:sticky;top:0}pre{white-space:pre-wrap;background:#f4f4f4;padding:8px}h2{margin-top:28px}</style>
<h1>Story engine card review</h1><pre>%s</pre>
<h2>1. Story-World bridge (60 cards, all old-text fallback)</h2>%s
<h2>3. Low-confidence cards (236)</h2>%s
<h2>4. Booklet differences (wrong baseline, first part only)</h2><pre>%s</pre>'''%(summ,table('1_story_world_bridge.csv'),table('3_low_confidence.csv'),md)
os.makedirs('/portainer/Files/browser-files/show',exist_ok=True)
open('/portainer/Files/browser-files/show/story-engine-review.html','w').write(page)
print('ok',len(page))
