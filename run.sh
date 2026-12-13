#!/usr/bin/env bash
# Build the web app and serve everything on http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")"

command -v node >/dev/null || { echo "Install Node 20+:  brew install node"; exit 1; }
command -v python3 >/dev/null || { echo "Install Python:  brew install python"; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Python 3.10+ needed:  brew install python"; exit 1; }

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements.txt -r backend/requirements-dev.txt
if [ -n "${DATABASE_URL:-}${REDIS_URL:-}${MONGO_URL:-}${KAFKA_BOOTSTRAP:-}" ]; then
  .venv/bin/pip install -q -r backend/requirements-infra.txt
fi
(cd web && npm install --silent && npm run build)

# HOST=0.0.0.0 lets a phone on the same Wi-Fi open the app
exec .venv/bin/python scripts/start.py --no-browser
