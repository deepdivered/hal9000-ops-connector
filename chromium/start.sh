#!/bin/bash
# Plain Chromium on a virtual screen, shown over real VNC on 5900 (same password file as before).
export DISPLAY=:1 HOME=/config
rm -f /tmp/.X1-lock /tmp/.X11-unix/X1 2>/dev/null
Xvfb :1 -screen 0 2340x1080x24 -nolisten tcp &
sleep 2
openbox &
x11vnc -display :1 -forever -shared -noxdamage -defer 10 -wait 10 -nodpms -xrandr -rfbport 5900 -passwdfile /config/.vnc-pass -bg -o /tmp/x11vnc.log
python3 /screen-agent/agent.py &
(while true; do python3 /panel.py; sleep 2; done) &
# scroll speed: the "Slow scroll" extension (side bar Scroll +/-), force-installed by Chrome policy from this local server.
# (Branded Chrome ignores --load-extension; --disable-background-networking would block this install, so it is left off.)
(while true; do python3 -m http.server 8099 --bind 127.0.0.1 --directory /config/slowscroll-ext/pub >/dev/null 2>&1; sleep 2; done) &
while true; do
  if ! pgrep -x chrome >/dev/null; then
    sed -i "s/\"exit_type\":\"Crashed\"/\"exit_type\":\"Normal\"/;s/\"exited_cleanly\":false/\"exited_cleanly\":true/" /config/chromium-profile/Default/Preferences /config/chromium-profile/Local\ State 2>/dev/null
    google-chrome-stable --no-sandbox --disable-features=DisableLoadExtensionCommandLineSwitch,Translate,MediaRouter,OptimizationHints --disable-dev-shm-usage --no-first-run --no-default-browser-check \
      --user-data-dir=/config/chromium-profile --remote-debugging-port=9222 \
      --remote-allow-origins='*' --start-maximized --disable-gpu --test-type --disable-session-crashed-bubble --top-chrome-touch-ui=enabled --renderer-process-limit=6 --js-flags=--max-old-space-size=2048 --disable-component-update --disable-sync --disable-default-apps --no-pings --force-device-scale-factor=1.5 >/tmp/chr.log 2>&1 &
  fi
  # auto-open: Chrome up but no tab/window for 2 checks in a row -> open a new tab (CDP createTarget makes a window if needed)
  if pgrep -x chrome >/dev/null; then
    python3 -c 'import json,sys,urllib.request as u
try: t=json.load(u.urlopen("http://127.0.0.1:9222/json/list",timeout=3))
except Exception: sys.exit(2)
sys.exit(0 if any(x.get("type")=="page" and not x.get("url","").startswith("devtools://") for x in t) else 1)' 2>/dev/null; rc=$?
    if [ $rc -eq 1 ]; then nowin=$(( ${nowin:-0} + 1 )); else nowin=0; fi
    if [ "${nowin:-0}" -ge 2 ]; then
      python3 -c 'import urllib.request as u;u.urlopen(u.Request("http://127.0.0.1:9222/json/new?chrome://newtab/",method="PUT"),timeout=5)' >/dev/null 2>&1 || python3 -c 'import urllib.request as u;u.urlopen(u.Request("http://127.0.0.1:9222/json/new",method="PUT"),timeout=5)' >/dev/null 2>&1
      sleep 1; for w in $(xdotool search --onlyvisible --class google-chrome 2>/dev/null); do xdotool windowstate --add MAXIMIZED_VERT,MAXIMIZED_HORZ $w 2>/dev/null || xdotool windowmove $w 0 0 windowsize $w 100% 100%; done
      nowin=0
    fi
  fi
  sleep 5
done
