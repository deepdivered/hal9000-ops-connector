// Scroll speed multiplier F (1 = normal). Changed with Shift+F8 (faster) and Shift+F9 (slower), saved between restarts.
let F=0.4;
chrome.storage.local.get('F',v=>{if(v.F)F=v.F;});
chrome.storage.onChanged.addListener(c=>{if(c.F)F=c.F.newValue;});
function toast(){if(window!==top)return;let t=document.getElementById('__ss');if(!t){t=document.createElement('div');t.id='__ss';t.style.cssText='position:fixed;left:20px;bottom:20px;z-index:2147483647;background:#000c;color:#fff;font:28px sans-serif;padding:12px 20px;border-radius:10px';(document.body||document.documentElement).appendChild(t);}t.textContent='Scroll speed '+Math.round(F*100)+'%';t.style.display='block';clearTimeout(t._h);t._h=setTimeout(()=>t.style.display='none',1200);}
function sc(el){for(;el&&el!==document.documentElement;el=el.parentElement){const s=getComputedStyle(el);if(/(auto|scroll)/.test(s.overflowY)&&el.scrollHeight>el.clientHeight)return el;}return document.scrollingElement;}
addEventListener('wheel',e=>{if(e.ctrlKey||e.defaultPrevented)return;e.preventDefault();sc(e.target).scrollBy({top:e.deltaY*F,left:e.deltaX*F,behavior:'instant'});},{passive:false,capture:true});
addEventListener('keydown',e=>{if(!e.shiftKey||(e.key!=='F8'&&e.key!=='F9'))return;e.preventDefault();F=Math.min(3,Math.max(0.02,Math.round((F*(e.key==='F8'?1.25:0.8))*100)/100));chrome.storage.local.set({F});toast();},true);
