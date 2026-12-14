# hal9000-chromium (image `hal9000-chromium:chrome`)

Plain Chrome on Xvfb, shown over x11vnc (port 5900, password file `/config/.vnc-pass`, not in git).
The ops connector drives it through the DevTools port (9222, relayed to 9223 by `chromium-cdp`).

- Build: `docker build -t hal9000-chromium:chrome .`
- `screen-agent/` is mounted read-only at `/screen-agent` (see `ops/compose.yml`); it is not copied into the image.
- `panel.py` = on-screen button panel, `scrolld.py` = wheel-speed thinning, `slowscroll/` = scroll-speed extension.

## What a second install needs (the live setup)
- `start.sh` here is the version actually used (Xvfb, openbox, x11vnc on 5900 with `/config/.vnc-pass`, screen-agent, panel, local update server for the scroll extension). It is baked into the image by the Dockerfile; the compose example can also mount it read-only to change it without rebuilding.
- `panel.py` = the on-screen button panel; `scrolld.py` is only used by the older start script.
- `slowscroll/` = the scroll-speed / grab-to-scroll extension. Run `build-slowscroll.sh` once to sign it with your OWN key and write the Chrome policy (the signing key stays on your server, never in git).
- Create the VNC password file yourself: `x11vnc -storepasswd` inside the container, or write it with `docker run --rm -v <config>:/config <image> x11vnc -storepasswd <password> /config/.vnc-pass`. Never reuse another person's password.
