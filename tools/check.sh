#!/bin/bash
# Syntax check before running or saving a file: check.sh FILE...   (.sh/.bash, .py, .json, .yml/.yaml)
rc=0
for f in "$@"; do
  r=0
  case "$f" in
    *.sh|*.bash)
      bash -n "$f" || r=1
      if command -v shellcheck >/dev/null; then shellcheck -s bash -S warning "$f" || r=1; fi ;;
    *.py) python3 -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' "$f" || r=1 ;;
    *.json) jq empty "$f" || r=1 ;;
    *.yml|*.yaml)
      if python3 -I -c 'import yaml' 2>/dev/null; then python3 -I -c 'import yaml,sys; yaml.safe_load(open(sys.argv[1]))' "$f" || r=1
      else echo "skip $f (no PyYAML)"; continue; fi ;;
    *) echo "skip $f (unknown type)"; continue ;;
  esac
  if [ "$r" = 0 ]; then echo "OK   $f"; else echo "FAIL $f"; rc=1; fi
done
exit "$rc"
