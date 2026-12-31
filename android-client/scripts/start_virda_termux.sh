#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi
if ! command -v python >/dev/null 2>&1; then
  pkg install -y python
fi
# Termux manages pip itself. Do not self-upgrade it.
python -m pip install -r requirements.txt
exec python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
