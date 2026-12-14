// 1) Wheel speed F (1 = normal). Shift+F8 faster, Shift+F9 slower (side bar Scroll +/-).
// 2) Grab to scroll: press and drag on a page and it follows the pointer 1:1, stopping when released
//    (made for a VNC app where one finger = held mouse drag). A short tap still clicks. Shift+F10 turns it on/off.
let F=0.5, G=true;
chrome.storage.local.get(['F','G'],v=>{if(v.F)F=v.F;if(v.G===false)G=false;});
chrome.storage.onChanged.addListener(c=>{if(c.F)F=c.F.newValue;if(c.G)G=c.G.newValue;});
function toast(msg){if(window!==top)return;let t=document.getElementById('__ss');if(!t){t=document.createElement('div');t.id='__ss';t.style.cssText='position:fixed;left:20px;bottom:20px;z-index:2147483647;background:#000c;color:#fff;font:28px sans-serif;padding:12px 20px;border-radius:10px;pointer-events:none';(document.body||document.documentElement).appendChild(t);}t.textContent=msg;t.style.display='block';clearTimeout(t._h);t._h=setTimeout(()=>t.style.display='none',1400);}
function canY(el,dy){const s=getComputedStyle(el);return /(auto|scroll|overlay)/.test(s.overflowY)&&el.scrollHeight>el.clientHeight+1&&(dy<0?el.scrollTop>0:el.scrollTop+el.clientHeight<el.scrollHeight-1);}
function canX(el,dx){const s=getComputedStyle(el);return /(auto|scroll|overlay)/.test(s.overflowX)&&el.scrollWidth>el.clientWidth+1&&(dx<0?el.scrollLeft>0:el.scrollLeft+el.clientWidth<el.scrollWidth-1);}
function sc(el,dy,dx){for(;el&&el.nodeType===1&&el!==document.documentElement&&el!==document.body;el=el.parentElement){if((dy&&canY(el,dy))||(dx&&!dy&&canX(el,dx)))return el;}return document.scrollingElement||document.documentElement;}
addEventListener('wheel',e=>{if(e.ctrlKey||e.defaultPrevented)return;
  const k=e.deltaMode===1?40:e.deltaMode===2?innerHeight:1;
  const dy=e.deltaY*k*F, dx=e.deltaX*k*F;
  e.preventDefault();sc(e.target,dy,dx).scrollBy({top:dy,left:dx,behavior:'instant'});},{passive:false,capture:true});
addEventListener('keydown',e=>{if(!e.shiftKey)return;
  if(e.key==='F8'||e.key==='F9'){e.preventDefault();e.stopPropagation();F=Math.min(3,Math.max(0.05,Math.round((F*(e.key==='F8'?1.25:0.8))*100)/100));chrome.storage.local.set({F});toast('Scroll speed '+Math.round(F*100)+'%');}
  else if(e.key==='F10'){e.preventDefault();e.stopPropagation();G=!G;chrome.storage.local.set({G});toast('Grab to scroll '+(G?'on':'off'));}},true);
// ---- grab to scroll ----
const SKIP='input,textarea,select,option,button,[contenteditable=""],[contenteditable="true"],canvas,video,audio,iframe,embed,object,[draggable="true"],[role="slider"],[role="scrollbar"],.leaflet-container,.mapboxgl-map,.gm-style';
let d=null, eatClick=false;
addEventListener('mousedown',e=>{d=null;if(!G||e.button!==0||e.ctrlKey||e.shiftKey||e.altKey||e.metaKey)return;
  const t=e.target; if(!(t instanceof Element)||t.closest(SKIP))return;
  if(e.offsetX>t.clientWidth&&t.clientWidth>0)return; // on a scrollbar
  d={x:e.clientX,y:e.clientY,lx:e.clientX,ly:e.clientY,t,on:false,el:null};},true);
addEventListener('mousemove',e=>{if(!d)return;if(!(e.buttons&1)){d=null;return;}
  if(!d.on){if(Math.abs(e.clientY-d.y)<8&&Math.abs(e.clientX-d.x)<8)return;
    d.on=true;getSelection()&&getSelection().removeAllRanges();document.documentElement.style.userSelect='none';
    const dy=d.y-e.clientY,dx=d.x-e.clientX;d.el=sc(d.t,Math.abs(dy)>=Math.abs(dx)?dy:0,Math.abs(dy)>=Math.abs(dx)?0:dx);}
  const dy=d.ly-e.clientY,dx=d.lx-e.clientX;d.lx=e.clientX;d.ly=e.clientY;
  d.el.scrollBy({top:dy,left:dx,behavior:'instant'});
  e.preventDefault();e.stopPropagation();},true);
function end(e){if(d&&d.on){eatClick=true;setTimeout(()=>eatClick=false,50);document.documentElement.style.userSelect='';e&&e.preventDefault();e&&e.stopPropagation();}d=null;}
addEventListener('mouseup',end,true);
addEventListener('click',e=>{if(eatClick){eatClick=false;e.preventDefault();e.stopPropagation();}},true);
addEventListener('dragstart',e=>{if(d&&G){e.preventDefault();}},true);
addEventListener('selectstart',e=>{if(d&&d.on)e.preventDefault();},true);
