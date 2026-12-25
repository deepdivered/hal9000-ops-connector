import tkinter as tk, subprocess
K=[[("Pg Up","Prior"),("Zoom +","ctrl+equal")],[("Pg Dn","Next"),("Zoom -","ctrl+minus")],[("Cache","ctrl+shift+Delete"),("Scroll +","shift+F8")],[("Scroll -","shift+F9"),("Fit","@fit")],[("Back","alt+Left"),("Fwd","alt+Right")],[("Tab","ctrl+t"),("Win","ctrl+n")],[("Hard R","ctrl+shift+r"),("Full screen","F11")]]
r=tk.Tk(); r.configure(bg="#222"); r.title("spacer")
try: r.attributes("-type","dock")
except Exception: r.overrideredirect(True); r.attributes("-topmost",True)
p=tk.Toplevel(r); p.title("btnpanel"); p.configure(bg="#222"); p.overrideredirect(True); p.attributes("-topmost",True)
c=tk.Toplevel(r); c.title("cover"); c.configure(bg="#1f2020"); c.overrideredirect(True); c.attributes("-topmost",True)
st={"last":None}
def getf():
    try: return float(open("/tmp/scrollf").read())
    except Exception: return 0.4
bn={}
def press(k,n):
    if k.startswith("@s:"):
        f=min(3,max(0.02,round(getf()*float(k[3:]),3))); open("/tmp/scrollf","w").write(str(f))
        bn[n].config(text="%d%%"%round(f*100)); r.after(1500,lambda:bn[n].config(text=n))
    elif k=="@fit": fitall()
    else: subprocess.Popen(["xdotool","key","--clearmodifiers",k])
def size():
    try: w,h=map(int,subprocess.check_output(["xdotool","getdisplaygeometry"]).split()); return w,h
    except Exception: return r.winfo_screenwidth(),r.winfo_screenheight()
def strut(w,h,pw):
    if st["last"]==(w,h): return
    st["last"]=(w,h)
    try: ids=subprocess.check_output(["xdotool","search","--name","^spacer$"]).split()
    except Exception: ids=[]
    for i in ids:
        i=i.decode()
        subprocess.run(["xprop","-id",i,"-f","_NET_WM_STRUT_PARTIAL","32c","-set","_NET_WM_STRUT_PARTIAL","0,%d,0,0,0,0,0,%d,0,0,0,0"%(pw,h-1)])
        subprocess.run(["xprop","-id",i,"-f","_NET_WM_STRUT","32c","-set","_NET_WM_STRUT","0,%d,0,0"%pw])
def layout():
    w,h=size(); bh=min(130,h//len(K)); PW=200
    r.geometry("%dx%d+%d+0"%(PW,h,w-PW)); p.geometry("%dx%d+%d+0"%(PW,h,w-PW)); p.lift(); c.geometry("155x58+%d+0"%(w-PW-155)); c.lift()
    k=0
    for ri,row in enumerate(K):
        bw=PW//len(row)
        for ci in range(len(row)):
            btn[k].place(x=ci*bw,y=ri*bh,width=bw-3,height=bh-4); k+=1
    r.update_idletasks(); strut(w,h,PW)
btn=[]
for row in K:
    for n,k in row:
        b=tk.Button(p,text=n,font=("Liberation Sans",22 if len(row)==1 else 17,"bold"),bg="#333",fg="white",command=lambda k=k,n=n:press(k,n)); bn[n]=b; btn.append(b)
def fit(i):
    # keep Chrome out from under the bar (the screen size changes when the VNC app connects)
    try:
        g=subprocess.check_output(["xdotool","getwindowgeometry","--shell",i]).decode()
        g=dict(l.split("=") for l in g.split())
        w,h=size(); aw=w-200
        if int(g["X"])+int(g["WIDTH"])>aw+2 or int(g["WIDTH"])<aw-40:
            subprocess.run(["xdotool","windowmove",i,"0","0","windowsize",i,str(aw),str(h)])
    except Exception: pass
def fitall():
    # Fit button: put every normal Chrome window at the left edge, full height, filling everything left of the bar
    try:
        w,h=size(); aw=w-200
        out=subprocess.check_output(["xprop","-root","_NET_CLIENT_LIST"]).decode()
        for i in out.split("#")[1].replace(","," ").split():
            t=subprocess.check_output(["xprop","-id",i,"WM_CLASS","_NET_WM_STATE"]).decode()
            if "hrom" in t and "_NET_WM_STATE_FULLSCREEN" not in t:
                subprocess.run(["xdotool","windowmove",i,"0","0","windowsize",i,str(aw),str(h)])
    except Exception: pass
def restore():
    fs=False
    try:
        out=subprocess.check_output(["xprop","-root","_NET_CLIENT_LIST"]).decode()
        for i in out.split("#")[1].replace(","," ").split():
            t=subprocess.check_output(["xprop","-id",i,"WM_CLASS","_NET_WM_STATE"]).decode()
            if "hrom" in t and "_NET_WM_STATE_HIDDEN" in t: subprocess.run(["xdotool","windowactivate",i])
            if "hrom" in t and "_NET_WM_STATE_FULLSCREEN" in t: fs=True
            elif "hrom" in t and "_NET_WM_STATE_MAXIMIZED_HORZ" in t: fit(i)
    except Exception: pass
    if fs: c.withdraw()
    else: c.deiconify(); c.lift(); p.lift()
def tick(): layout(); restore(); r.after(3000,tick)
tick(); r.mainloop()
