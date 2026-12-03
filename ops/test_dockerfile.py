"""Every local module imported by the image's files must be COPY'd by the Dockerfile.  python test_dockerfile.py"""
import os
import re

here = os.path.dirname(os.path.abspath(__file__))
copied = []
for line in open(os.path.join(here, "Dockerfile")):
    if line.startswith("COPY ") and ".py" in line:
        copied += [x for x in line.split()[1:-1]]
need = set()
for f in copied:
    for m in re.findall(r"^\s*(?:import|from)\s+(\w+)", open(os.path.join(here, f)).read(), re.M):
        if os.path.exists(os.path.join(here, m + ".py")):
            need.add(m + ".py")
missing = need - set(copied)
print("all good" if not missing else f"Dockerfile does not COPY: {sorted(missing)}")
raise SystemExit(1 if missing else 0)
