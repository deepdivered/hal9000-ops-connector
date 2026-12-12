# hal9000-chromium (image `hal9000-chromium:chrome`)

Plain Chrome on Xvfb, shown over x11vnc (port 5900, password file `/config/.vnc-pass`, not in git).
The ops connector drives it through the DevTools port (9222, relayed to 9223 by `chromium-cdp`).

- Build: `docker build -t hal9000-chromium:chrome .`
- `screen-agent/` is mounted read-only at `/screen-agent` (see `ops/compose.yml`); it is not copied into the image.
- `panel.py` = on-screen button panel, `scrolld.py` = wheel-speed thinning, `slowscroll/` = scroll-speed extension.
