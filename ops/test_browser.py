"""Address rules for the look-only browser. Needs no Chrome:  python test_browser.py"""
import os

os.environ["BROWSER_BLOCK"] = "192.168.1.10:80,192.168.1.1,10.9.0.0/16,:9443"

import browser as b  # noqa: E402

OK = ["http://192.168.1.50:8080/", "https://192.168.1.10:8443/x", "http://192.0.2.7/", "http://8.8.8.8/", "data:text/html,hi"]
BAD = [
    "http://127.0.0.1/", "http://localhost:3000/", "http://[::1]/", "http://169.254.169.254/latest",
    "http://172.17.0.1/", "http://192.168.1.10/", "http://192.168.1.1:8080/", "http://10.9.4.4/",
    "http://192.168.1.50:9443/", "http://192.168.1.50:2375/", "http://192.168.1.50:22/", "http://192.168.1.50:9222/", "http://192.168.1.50:9223/",
    "file:///etc/passwd", "ftp://192.168.1.50/", "javascript:alert(1)", "http:///nohost",
]
failed = 0
for u in OK:
    try:
        b.check_url(u)
    except b.BrowseError as e:
        failed += 1; print("WRONGLY BLOCKED", u, e)
for u in BAD:
    try:
        b.check_url(u)
        failed += 1; print("NOT BLOCKED", u)
    except b.BrowseError:
        pass
b.ALLOW_INTERNET = False
try:
    b.check_url("http://8.8.8.8/"); failed += 1; print("internet not refused when switched off")
except b.BrowseError:
    pass
b.check_url("http://192.168.1.50/")
print("FAILED" if failed else f"all {len(OK) + len(BAD) + 2} address checks passed")
raise SystemExit(1 if failed else 0)
