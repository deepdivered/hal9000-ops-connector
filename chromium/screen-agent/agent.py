# Screen agent for the server browser: screenshot, click, type, key on the X display. Only the tools container may call it.
import io, json, os, subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import ImageGrab
DISP = os.environ.get("DISPLAY", ":1")


class H(BaseHTTPRequestHandler):
    def _ok(self):
        # web pages always send Origin and can't add this header without a preflight we never answer
        if self.headers.get("Origin") or self.headers.get("X-Screen-Agent") != "1":
            self.send_error(403)
            return False
        return True

    def _send(self, code, data, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._ok():
            return
        if self.path != "/screenshot":
            return self.send_error(404)
        img = ImageGrab.grab(xdisplay=DISP)
        b = io.BytesIO()
        img.save(b, "PNG")
        self._send(200, b.getvalue(), "image/png", {"X-Size": f"{img.width}x{img.height}"})

    def do_POST(self):
        if not self._ok():
            return
        try:
            q = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/click":
                btn = {"left": "1", "middle": "2", "right": "3"}.get(q.get("button", "left"), "1")
                cmd = ["xdotool", "mousemove", str(int(q["x"])), str(int(q["y"])),
                       "click", "--repeat", "2" if q.get("double") else "1", btn]
            elif self.path == "/type":
                cmd = ["xdotool", "type", "--delay", "20", "--", str(q["text"])]
            elif self.path == "/key":
                cmd = ["xdotool", "key", "--", str(q["key"])]
            else:
                return self.send_error(404)
        except Exception:
            return self.send_error(400)
        r = subprocess.run(cmd, env=dict(os.environ, DISPLAY=DISP), capture_output=True, text=True, timeout=20)
        self._send(200, json.dumps({"ok": r.returncode == 0, "error": r.stderr[-300:]}).encode(), "application/json")

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("0.0.0.0", 9224), H).serve_forever()
