#!/usr/bin/python3 -I
"""Server health for the Magic Mirror box. Read-only checks; runs every 2 minutes from OMV scheduled tasks."""
import json, os, re, shutil, subprocess, time, urllib.request
GLANCES = "http://100.125.227.15:61208/api/4/"
OUT = "/Compose/magicmirror/modules/MMM-ServerStats/server.json"

def run(*cmd, timeout=40):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(cmd[0] + ": " + r.stderr[:200])
    return r.stdout

def safe(f):
    try:
        return f()
    except Exception as e:
        print(f.__name__, e)
        return None

def cpu_times():
    v = [int(x) for x in open("/proc/stat").readline().split()[1:9]]
    return sum(v), v[3] + v[4]

def ram():
    m = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
    return {"used_gb": round((m["MemTotal"] - m["MemAvailable"]) / 1048576, 1), "total_gb": round(m["MemTotal"] / 1048576, 1)}

def top():
    rows = []
    for l in run("docker", "stats", "--no-stream", "--format", "{{json .}}").splitlines():
        d = json.loads(l)
        try:
            rows.append({"name": d["Name"], "cpu": round(float(d["CPUPerc"].rstrip("%")) / os.cpu_count(), 1), "ram": d["MemUsage"].split(" / ")[0]})
        except ValueError:
            pass
    return sorted(rows, key=lambda r: -r["cpu"])[:4]

def problems():
    out = [l.split()[0] + " (service failed)" for l in run("systemctl", "list-units", "--failed", "--plain", "--no-legend").splitlines() if l.strip()]
    for l in run("docker", "ps", "-a", "--format", "{{.Names}}|{{.State}}|{{.Status}}").splitlines():
        n, state, status = l.split("|", 2)
        if "(unhealthy)" in status:
            out.append(n + " (unhealthy)")
        elif state in ("restarting", "dead"):
            out.append(n + " (" + state + ")")
    return out

def log_errors():
    # nmbd (Windows network name lookup) repeats a harmless message all day, so it is left out
    n = 0
    for l in run("journalctl", "-p", "err", "--since", "-1h", "-q", "-o", "json", "--output-fields=SYSLOG_IDENTIFIER,MESSAGE", "--no-pager").splitlines():
        if json.loads(l).get("SYSLOG_IDENTIFIER") != "nmbd":
            n += 1
    return n

def glances(name):
    with urllib.request.urlopen(GLANCES + name, timeout=8) as r:
        return json.load(r)

def temp_c():
    return next(x["value"] for x in glances("sensors") if x["label"] == "Package id 0")

def swap_pct():
    return round(glances("memswap")["percent"])

def disks():
    out = []
    for name, path in (("Storage free", "/srv/mergerfs/storage"), ("System disk free", "/")):
        d = shutil.disk_usage(path)
        out.append({"name": name, "free_gb": round(d.free / 1e9), "used_pct": round(100 * d.used / (d.used + d.free))})
    return out

def omv():
    d = json.loads(run("omv-rpc", "-u", "admin", "System", "getInformation"))
    return {"updates": d["availablePkgUpdates"], "reboot": d["rebootRequired"], "unsaved": d["configDirty"]}

def notices():
    # OMV emails its notifications; the mail log keeps each subject line. Newest of each kind, last 7 days.
    seen = {}
    for l in run("journalctl", "-t", "postfix/smtp", "--since", "-7d", "-q", "-o", "short-unix", "--no-pager").splitlines():
        m = re.search(r"replace: header Subject: .*: Subject: \[[^]]*\] (.+)$", l)
        if not m:
            continue
        text = m.group(1).strip()
        if "used to log in" in text:
            text = "Sign-in to the OMV web page"
        text = re.sub(r"\S+@\S+", "", text)[:70]
        seen[re.sub(r"\d+", "#", text)] = {"time": int(float(l.split()[0])), "text": text}
    return sorted(seen.values(), key=lambda n: -n["time"])[:4]

def packages():
    # USPS count for today, saved by Home Assistant when the daily USPS email arrives
    try:
        d = json.load(open("/Compose/homeassistant/config/packages_today.json"))
    except FileNotFoundError:
        return 0
    return d["count"] if d["date"] == time.strftime("%Y-%m-%d") else 0

t0, i0 = cpu_times()
time.sleep(2)
t1, i1 = cpu_times()
data = {"cpu": round(100 * (1 - (i1 - i0) / max(1, t1 - t0))), "ram": safe(ram), "top": safe(top), "problems": safe(problems),
        "log_errors_1h": safe(log_errors), "omv": safe(omv), "notices": safe(notices), "temp_c": safe(temp_c), "swap_pct": safe(swap_pct), "disks": safe(disks), "packages": safe(packages),
        "uptime_s": int(float(open("/proc/uptime").read().split()[0])), "updated": int(time.time())}
with open(OUT + ".tmp", "w") as f:
    json.dump(data, f)
os.chmod(OUT + ".tmp", 0o644)
os.replace(OUT + ".tmp", OUT)
