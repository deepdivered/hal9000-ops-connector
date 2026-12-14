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
    google-chrome-stable --no-sandbox --disable-features=DisableLoadExtensionCommandLineSwitch,Translate,MediaRouter,OptimizationHints --disable-dev-shm-usage --no-first-run --no-default-browser-check \
      --user-data-dir=/config/chromium-profile --remote-debugging-port=9222 \
      --remote-allow-origins='*' --start-maximized --disable-gpu --test-type --disable-session-crashed-bubble --top-chrome-touch-ui=enabled --renderer-process-limit=6 --js-flags=--max-old-space-size=2048 --disable-component-update --disable-sync --disable-default-apps --no-pings --force-device-scale-factor=1.5 >/tmp/chr.log 2>&1 &
  fi
  sleep 5
done
