"""Tiny fake Docker API for testing the connector without Docker. Not used in production."""
import http.server
import json


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/containers/json":
            b = [{"Id": "a" * 64, "Names": ["/web"], "Image": "nginx", "State": "running", "Status": "Up",
                  "Ports": [{"PublicPort": 80, "PrivatePort": 80, "Type": "tcp"}], "Labels": {}}]
        elif p == "/containers/web/json":
            b = {"Name": "/web", "Config": {"Image": "nginx", "Env": ["DB_PASSWORD=hunter2", "TZ=UTC"], "Tty": True, "Labels": {}},
                 "HostConfig": {"Privileged": False}, "State": {"Status": "running"}, "Mounts": []}
        elif p == "/containers/web/logs":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"hello log\n")
            return
        else:
            b = {}
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(b).encode())


if __name__ == "__main__":
    http.server.HTTPServer(("127.0.0.1", 2375), H).serve_forever()
