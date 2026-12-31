#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python - <<'PY'
from pathlib import Path
import secrets
p=Path('.env')
text=p.read_text() if p.exists() else ''
if 'VIRDA_BRIDGE_TOKEN=' not in text:
    token=secrets.token_urlsafe(36)
    with p.open('a') as f:
        if text and not text.endswith('\n'): f.write('\n')
        f.write('VIRDA_BRIDGE_TOKEN='+token+'\n')
    print('BRIDGE_TOKEN_CREATED=YES')
else:
    print('BRIDGE_TOKEN_CREATED=NO (existing token retained)')
# Protect both newly-created and pre-existing credentials.
try:
    p.chmod(0o600)
except OSError as exc:
    raise SystemExit(f'Cannot secure .env permissions: {exc}')
print('Token stays in .env; do not share it.')
PY
python - <<'PY'
from pathlib import Path
p=Path('scripts/start_virda_termux.sh')
s=p.read_text()
old='cd "$(dirname "$0")/.."\n'
new=old+'if [ -f .env ]; then\n  set -a\n  . ./.env\n  set +a\nfi\n'
if 'set -a' not in s: p.write_text(s.replace(old,new,1))
PY
python -m pip install -r requirements.txt
python -m compileall -q app
printf '\nBridge installed. Restart Virda with: bash scripts/start_virda_termux.sh\n'
