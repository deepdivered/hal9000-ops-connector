# Thins mouse-wheel scrolling for the whole screen. Factor lives in /tmp/scrollf (1 = normal, 0.4 = 40 percent).
from Xlib import X, display
from Xlib.ext import xtest
d=display.Display(); root=d.screen().root
def F():
    try: return float(open("/tmp/scrollf").read())
    except Exception: return 0.4
def grab():
    for b in (4,5): root.grab_button(b,X.AnyModifier,True,X.ButtonPressMask|X.ButtonReleaseMask,X.GrabModeAsync,X.GrabModeAsync,X.NONE,X.NONE)
    d.sync()
def ungrab():
    for b in (4,5): root.ungrab_button(b,X.AnyModifier)
    d.sync()
grab(); acc=0.0
while True:
    e=d.next_event()
    if e.type==X.ButtonRelease and e.detail in (4,5):
        acc+=F(); n=int(acc); acc-=n
        if n:
            ungrab()
            for _ in range(n):
                xtest.fake_input(d,X.ButtonPress,e.detail); xtest.fake_input(d,X.ButtonRelease,e.detail)
            d.sync(); grab()
