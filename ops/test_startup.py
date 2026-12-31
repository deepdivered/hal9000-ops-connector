"""Startup test: the connector must import and register its tools. Catches crash-on-start bugs before a deploy.
Run:  python test_startup.py
"""
import asyncio
import os
import sys

os.environ.setdefault("SECRET_PATH", "x" * 40)
os.environ.setdefault("PUBLIC_HOST", "example.invalid")
os.environ.setdefault("APPROVER_URL", "http://approver:8080")
os.environ.setdefault("INTERNAL_TOKEN", "t" * 40)
os.environ.setdefault("READER_URL", "http://pdf-pages:8090/")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import server  # noqa: E402  (a crash here is the failure this test exists to catch)

names = {t.name for t in asyncio.run(server.server.list_tools())}
want = {"browse_screenshot", "browse_text", "browse_report", "browse_logins",
        "browse_as_screenshot", "browse_as_text", "browse_as_report", "run_command", "command_status",
        "pdf_find", "pdf_search", "pdf_page", "doc_find", "doc_read", "doc_page", "archive_list"}
missing = want - names
print("tools:", ", ".join(sorted(names)))
print("PASS connector imports and lists its tools" if not missing else f"FAIL missing tools: {sorted(missing)}")
sys.exit(1 if missing else 0)
