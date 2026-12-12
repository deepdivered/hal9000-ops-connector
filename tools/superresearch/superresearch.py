#!/usr/bin/env python3
"""Super research runner. Runs INSIDE hal9000-ops-chromium-1 (debug port 127.0.0.1:9222).
Asks every AI the same question through the page DOM (no screenshots), saves text answers and
any generated images, and builds index.html. Never types passwords; skips AIs that are signed out."""
import sys, os, json, time, base64, hashlib, threading, argparse, html, urllib.request, urllib.parse
sys.path.insert(0, '/browser-files/superresearch/lib')
import websocket
CDP = 'http://127.0.0.1:9222'
SITES = {
 'gemini':     {'url': 'https://gemini.google.com/app', 'deep': ['Tools', 'Deep Research'], 'after': ['Start research']},
 'chatgpt':    {'url': 'https://chatgpt.com/', 'deep': ['Add files and more|^\\+$', 'Deep research'], 'after': ['Start|Confirm']},
 'perplexity': {'url': 'https://www.perplexity.ai/', 'deep': ['Research|Deep research'], 'after': []},
 'grok':       {'sel': 'div[contenteditable=true]', 'url': 'https://grok.com/', 'deep': ['DeepSearch|Deeper'], 'after': []},
 'manus':      {'url': 'https://manus.im/app', 'deep': [], 'after': []},
 'muse':       {'url': 'https://muse.ai/', 'deep': [], 'after': []},
 'metaai':     {'url': 'https://www.meta.ai/', 'deep': [], 'after': []},
}
SIGNED_OUT = ['log in', 'sign in', 'sign up', 'choose an account', 'session has ended', 'verify you are human', 'just a moment']

class Tab:
    def __init__(self, url):
        req = urllib.request.Request(CDP + '/json/new?' + urllib.parse.quote(url, safe=':/?=&%'), method='PUT')
        info = json.load(urllib.request.urlopen(req, timeout=20))
        self.id = info['id']; self.n = 0; self.imgs = {}
        self.ws = websocket.create_connection(info['webSocketDebuggerUrl'], timeout=60, suppress_origin=True)
        for m in ('Page.enable', 'Network.enable', 'Runtime.enable', 'DOM.enable'): self.cmd(m)
        self.cmd('Emulation.setFocusEmulationEnabled', enabled=True)
    def _event(self, m):
        mt, p = m.get('method'), m.get('params', {})
        if mt == 'Network.responseReceived' and p['response'].get('mimeType', '').startswith('image/'):
            self.imgs[p['requestId']] = [p['response']['mimeType'], p['response']['url'], 0]
        elif mt == 'Network.loadingFinished' and p['requestId'] in self.imgs:
            self.imgs[p['requestId']][2] = p.get('encodedDataLength', 0)
    def cmd(self, method, **params):
        self.n += 1; i = self.n
        self.ws.send(json.dumps({'id': i, 'method': method, 'params': params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get('id') == i:
                if 'error' in m: raise RuntimeError(f"{method}: {m['error']}")
                return m.get('result', {})
            self._event(m)
    def pump(self, secs):
        end = time.time() + secs; self.ws.settimeout(1)
        while time.time() < end:
            try: self._event(json.loads(self.ws.recv()))
            except websocket.WebSocketTimeoutException: pass
        self.ws.settimeout(60)
    def ev(self, expr):
        r = self.cmd('Runtime.evaluate', expression=expr, returnByValue=True, awaitPromise=True)
        return r.get('result', {}).get('value')
    def text(self): return self.ev('document.body.innerText') or ''
    def click_text(self, pat):
        js = ("(()=>{const re=new RegExp(%s,'i');const els=[...document.querySelectorAll('button,[role=button],[role=menuitem],[role=option],a,li,[tabindex]')]"
              ".filter(e=>e.offsetParent!==null&&e.getBoundingClientRect().height<120);"
              "const h=els.find(e=>re.test(((e.getAttribute('aria-label')||'')+' '+(e.innerText||'')).trim().slice(0,80)));"
              "if(!h)return false;h.scrollIntoView({block:'center'});h.click();return true})()") % json.dumps(pat)
        return bool(self.ev(js))
    def upload(self, paths):
        for attempt in (0, 1):
            root = self.cmd('DOM.getDocument', depth=-1, pierce=True)['root']['nodeId']
            ids = self.cmd('DOM.querySelectorAll', nodeId=root, selector='input[type=file]')['nodeIds']
            if ids:
                self.cmd('DOM.setFileInputFiles', files=paths, nodeId=ids[0]); return True
            if attempt == 0:
                self.click_text('attach|upload|add files|add photos|^\\+$'); time.sleep(1.5)
                self.click_text('upload (a )?file|upload files|upload from'); time.sleep(1)
        return False
    def drop_files(self, paths):
        import mimetypes
        items = [{'n': os.path.basename(x), 't': mimetypes.guess_type(x)[0] or 'application/octet-stream', 'b': base64.b64encode(open(x, 'rb').read()).decode()} for x in paths]
        js = """(async()=>{const items=%s;const dt=new DataTransfer();for(const it of items){const r=await fetch('data:'+it.t+';base64,'+it.b);const b=await r.blob();dt.items.add(new File([b],it.n,{type:it.t}));}
          const t=[...document.querySelectorAll('div[contenteditable=true],textarea,[role=textbox]')].filter(e=>e.offsetParent).pop()||document.body;
          for(const ty of ['dragenter','dragover','drop']){t.dispatchEvent(new DragEvent(ty,{bubbles:true,cancelable:true,dataTransfer:dt}));}
          return true})()""" % json.dumps(items)
        return bool(self.ev(js))
    def type_send(self, q, sel=None):
        js = """(()=>{const sel=%s;const c=[...document.querySelectorAll(sel||'textarea,div[contenteditable="true"],[role=textbox]')]
          .filter(e=>e.offsetParent&&e.getBoundingClientRect().width>200);const e=sel?c[0]:c[c.length-1];if(!e)return false;e.focus();return true})()""" % json.dumps(sel)
        if not self.ev(js): return False
        self.cmd('Page.bringToFront'); self.cmd('Input.insertText', text=q); time.sleep(2.5)
        for t in ('keyDown', 'keyUp'):
            self.cmd('Input.dispatchKeyEvent', type=t, key='Enter', code='Enter', windowsVirtualKeyCode=13, nativeVirtualKeyCode=13, text='\r' if t == 'keyDown' else '')
        time.sleep(3)
        if self.ev("(()=>{const e=document.activeElement;const t=(e&&(e.value||e.innerText))||'';return t.length>20})()"):
            self.click_text('^send|submit|send message|send prompt')
        return True
    def dom_images(self, skip):
        js = """(async()=>{const skip=new Set(%s);const out=[];for(const e of document.querySelectorAll('img')){const s=e.currentSrc||e.src||'';if(!(s.startsWith('blob:')||s.startsWith('data:image'))||skip.has(s)||e.naturalWidth<400)continue;
          try{const b=await (await fetch(s)).blob();const d=await new Promise(r=>{const f=new FileReader();f.onload=()=>r(f.result);f.readAsDataURL(b)});out.push({t:b.type,d:d.split(',')[1]})}catch(x){}}return out})()""" % json.dumps(list(skip))
        return self.ev(js) or []
    def close(self):
        try: self.ws.close(); urllib.request.urlopen(CDP + '/json/close/' + self.id, timeout=10)
        except Exception: pass

def new_lines(before, after, q=''):
    key = q[:40]; i = after.rfind(key) if key else -1
    if i >= 0:
        rest = after[i + len(key):]
        rest = rest.split('\n', 1)[1] if '\n' in rest else ''
        if rest.strip(): return rest.strip()
    seen = set(l.strip() for l in before.splitlines()); out = []
    for l in after.splitlines():
        if l.strip() and l.strip() not in seen: out.append(l)
    return '\n'.join(out)

def run_ai(name, cfg, a, res):
    r = res[name] = {'status': 'starting', 'text': '', 'images': [], 'notes': []}
    tab = None
    try:
        tab = Tab(cfg['url']); time.sleep(7); tab.pump(1)
        first = tab.text().lower()
        if any(s in first[:400] for s in SIGNED_OUT) and 'ask' not in first[:200]:
            r['status'] = 'skipped: looks signed out or blocked'; return
        if a.deep:
            for pat in cfg['deep']:
                if not tab.click_text(pat): r['notes'].append('deep-research option not found: ' + pat); break
                time.sleep(1.5)
        if a.files and not (tab.upload(a.files) or tab.drop_files(a.files)): r['notes'].append('could not attach files')
        time.sleep(3 if a.files else 0)
        before = tab.text(); tab.imgs.clear(); before_src = tab.ev('[...document.images].map(e=>e.currentSrc||e.src)') or []
        if not tab.type_send(a.question, cfg.get('sel')): r['status'] = 'failed: no prompt box found'; return
        r['status'] = 'waiting'; t0 = time.time(); time.sleep(20)
        for pat in (cfg['after'] if a.deep else []):
            if tab.click_text(pat): r['notes'].append('clicked: ' + pat); time.sleep(2)
        last, since = None, time.time(); stable = 90 if a.deep else 25
        while time.time() - t0 < a.max_wait:
            tab.pump(3)
            busy = tab.ev("!!document.querySelector('button[aria-label*=\"Stop\" i],[data-testid*=\"stop\" i]')")
            sig = (len(tab.text()), sum(1 for v in tab.imgs.values() if v[2] > 60000), busy)
            if sig != last: last, since = sig, time.time()
            if not busy and time.time() - since >= stable: break
        r['text'] = new_lines(before, tab.text(), a.question)[:40000]
        for rid, (mime, url, ln) in list(tab.imgs.items()):
            if ln < 60000 or mime not in ('image/png', 'image/jpeg', 'image/webp'): continue
            try:
                b = tab.cmd('Network.getResponseBody', requestId=rid)
                raw = base64.b64decode(b['body']) if b.get('base64Encoded') else b['body'].encode('latin1')
                h = hashlib.md5(raw).hexdigest()[:8]; ext = mime.split('/')[1].replace('jpeg', 'jpg')
                fn = f'images/{name}-{h}.{ext}'
                if fn not in r['images']:
                    open(os.path.join(a.out, fn), 'wb').write(raw); r['images'].append(fn)
            except Exception as e: r['notes'].append('image save failed: ' + str(e)[:80])
        try:
            for im in tab.dom_images(before_src):
                raw = base64.b64decode(im['d']); h = hashlib.md5(raw).hexdigest()[:8]; ext = (im['t'].split('/')[-1] or 'png').replace('jpeg', 'jpg')
                fn = f'images/{name}-dom-{h}.{ext}'
                if fn not in r['images']: open(os.path.join(a.out, fn), 'wb').write(raw); r['images'].append(fn)
        except Exception as e: r['notes'].append('dom image save failed: ' + str(e)[:80])
        r['status'] = 'done' if r['text'] else 'done: no answer text found'
    except Exception as e:
        r['status'] = 'failed: ' + str(e)[:200]
    finally:
        if tab: tab.close()

def write_outputs(a, res):
    for n, r in res.items(): open(os.path.join(a.out, n + '.txt'), 'w').write(r['text'])
    open(os.path.join(a.out, 'status.json'), 'w').write(json.dumps({n: {k: v for k, v in r.items() if k != 'text'} for n, r in res.items()}, indent=1))
    h = ['<meta charset=utf-8><meta name=viewport content="width=device-width"><body style="font-family:sans-serif;max-width:1000px;margin:auto;background:#111;color:#eee">',
         '<h1>Super research</h1><p>' + html.escape(a.question[:500]) + '</p>']
    for n, r in res.items():
        h.append(f'<h2>{n}: {html.escape(r["status"])}</h2>')
        for note in r['notes']: h.append('<p><i>' + html.escape(note) + '</i></p>')
        for im in r['images']:
            h.append(f'<p><a href="{im}" download><img src="{im}" style="max-width:100%"><br>Download {im}</a></p>')
        if r['text']: h.append('<details><summary>Answer text</summary><pre style="white-space:pre-wrap">' + html.escape(r['text']) + '</pre></details>')
    open(os.path.join(a.out, 'index.html'), 'w').write('\n'.join(h))

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--question-file', required=True); p.add_argument('--out', required=True)
    p.add_argument('--ais', default=','.join(SITES)); p.add_argument('--files', nargs='*', default=[])
    p.add_argument('--deep', action='store_true'); p.add_argument('--max-wait', type=int, default=0)
    a = p.parse_args()
    a.question = open(a.question_file).read().strip(); a.max_wait = a.max_wait or (1200 if a.deep else 240)
    os.makedirs(os.path.join(a.out, 'images'), exist_ok=True); res = {}
    ths = [threading.Thread(target=run_ai, args=(n, SITES[n], a, res)) for n in a.ais.split(',')]
    for t in ths: t.start(); time.sleep(4)
    while any(t.is_alive() for t in ths):
        write_outputs(a, res); time.sleep(10)
    write_outputs(a, res); open(os.path.join(a.out, 'DONE'), 'w').write('done')
