#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:$PATH"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DEPLOY_SCRIPT="/Users/macmini/.gemini/config/skills/zhang-sarl-deploy/scripts/deploy-static.sh"
if [[ ! -f "$DEPLOY_SCRIPT" ]]; then
  DEPLOY_SCRIPT="$HOME/.agents/skills/zhang-sarl-deploy/scripts/deploy-static.sh"
fi

rm -rf var/dist
mkdir -p var/dist
python3 radar.py export --out pilot/radar.html --agent-dir var/dist --base-url https://atlas.zhang.sarl

bash "$DEPLOY_SCRIPT" atlas "$ROOT/var/dist"

# Preserve /api/user/ reverse-proxy in atlas.zhang.sarl if atlas-auth.service is installed on server
SSH_KEY="$HOME/.ssh/agent/google_compute_engine"
SSH_OPTS=(-i "$SSH_KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=8)
if ! ssh "${SSH_OPTS[@]}" goalcaltest@136.69.187.27 "true" 2>/dev/null; then
  SSH_OPTS+=(-o "ProxyCommand=nc -X 5 -x 127.0.0.1:7897 %h %p")
fi
ssh "${SSH_OPTS[@]}" goalcaltest@136.69.187.27 'bash -s' <<'REMOTE'
set -euo pipefail
if systemctl is-active --quiet atlas-auth.service 2>/dev/null; then
  CONF="/etc/nginx/sites-available/atlas.zhang.sarl"
  if ! grep -q "location /api/user/" "$CONF"; then
    sudo python3 - "$CONF" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
txt = p.read_text(encoding="utf-8")
snippet = """
    location /api/user/ {
        proxy_pass http://127.0.0.1:8531;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
"""
idx = txt.rfind("}")
p.write_text(txt[:idx] + snippet + txt[idx:], encoding="utf-8")
PY
    sudo nginx -t && sudo systemctl reload nginx
  fi
fi
REMOTE
