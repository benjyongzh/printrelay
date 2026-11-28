#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
docker build -q -t printrelay:validation . >/dev/null
docker run --rm -u 0 -v "$root:/src" -w /src/backend --entrypoint sh printrelay:validation -c 'pip install -q pytest==8.4.1 && pytest -q'
PYTHONPATH="$root/backend/src" python3 "$root/scripts/simulate.py"
for stack in bambuddy mosquitto printrelay; do /opt/shared/compose.sh "$stack" config --quiet; done
