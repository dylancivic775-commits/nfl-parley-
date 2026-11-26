#!/bin/sh
# Run a Python script with the first interpreter that actually works (Windows Git Bash, Linux, macOS).
# Order: the repo's own venv (Windows layout, then POSIX), then python, py -3, python3. Each candidate is
# test-run first, so Windows "App execution alias" stubs that only open the Store are skipped.
here=$(cd "$(dirname "$0")/.." && pwd)
for p in "$here/.venv/Scripts/python.exe" "$here/.venv/bin/python" python "py -3" python3; do
  if $p -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
    exec $p "$@"
  fi
done
echo "No working Python 3.9+ found (tried .venv, python, py, python3)." >&2
exit 1
