#!/usr/bin/env bash
# Builds the "Slow scroll" extension for the HAL browser with YOUR OWN signing key and writes the Chrome policy that
# force-installs it from the browser's own local update server (127.0.0.1:8099, started by start.sh).
# Run once on the host (needs docker, openssl, python3), after building the image:  docker build -t ${SERVER_NAME}-chromium:chrome .
# The key never leaves your server and is never committed. Re-run after editing slowscroll/ (bump "version" in manifest.json first).
set -euo pipefail
CFG="${CFG:?set CFG to the browser config folder, e.g. /portainer/Files/AppData/Config/chromium/config}"
POL="${POL:?set POL to the policies folder, e.g. /portainer/Files/AppData/Config/chromium/policies}"
IMG="${IMG:?set IMG to your browser image, e.g. myserver-chromium:chrome}"
SRC="$(cd "$(dirname "$0")/slowscroll" && pwd)"
EXT="$CFG/slowscroll-ext"
mkdir -p "$EXT/src" "$EXT/pub/v2" "$POL"
cp "$SRC/manifest.json" "$SRC/s.js" "$EXT/src/"
[ -f "$EXT/slowscroll.pem" ] || { openssl genrsa -out "$EXT/slowscroll.pem" 2048 2>/dev/null; chmod 600 "$EXT/slowscroll.pem"; }
ID="$(openssl rsa -in "$EXT/slowscroll.pem" -pubout -outform DER 2>/dev/null | python3 -c '
import sys,hashlib
h=hashlib.sha256(sys.stdin.buffer.read()).hexdigest()[:32]
print("".join(chr(ord("a")+int(c,16)) for c in h))')"
VER="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$EXT/src/manifest.json")"
# pack with the same Chrome that will load it (runs inside a throw-away container with a virtual screen)
docker run --rm --entrypoint bash -v "$EXT:/ext" "$IMG" -c \
  'Xvfb :9 -nolisten tcp & sleep 2; DISPLAY=:9 HOME=/tmp google-chrome-stable --no-sandbox --disable-gpu --pack-extension=/ext/src --pack-extension-key=/ext/slowscroll.pem; ls /ext'
mv -f "$EXT/src.crx" "$EXT/pub/v2/slowscroll.crx"
cat > "$EXT/pub/v2/update.xml" <<XML
<?xml version='1.0' encoding='UTF-8'?>
<gupdate xmlns='http://www.google.com/update2/response' protocol='2.0'>
  <app appid='$ID'>
    <updatecheck codebase='http://127.0.0.1:8099/v2/slowscroll.crx' version='$VER' />
  </app>
</gupdate>
XML
printf '{"ExtensionInstallForcelist": ["%s;http://127.0.0.1:8099/v2/update.xml"]}\n' "$ID" > "$POL/slowscroll.json"
chmod -R a+rX "$EXT/pub" "$POL"
echo "Extension id $ID, version $VER. Restart the browser container so Chrome picks up the policy."
