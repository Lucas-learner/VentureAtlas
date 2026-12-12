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

ENV_FILE="${CF_ENV_FILE:-$HOME/.config/cloudflare/zhang-sarl.env}"
if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi
SSH_KEY="${SSH_KEY:-/Users/macmini/projects/GoalCal/var/cloud/google/ssh}"
SSH_KNOWN_HOSTS="${SSH_KNOWN_HOSTS:-/Users/macmini/projects/GoalCal/var/cloud/google/known_hosts}"
SERVER_IP="${SERVER_IP:-136.69.187.27}"
SSH_USER="${SSH_USER:-goalcaltest}"
SSH_PROXY="${SSH_PROXY:-127.0.0.1:7897}"
SSH_OPTS=(-i "$SSH_KEY" -o "UserKnownHostsFile=$SSH_KNOWN_HOSTS" -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=8 -o ServerAliveInterval=10 -o ServerAliveCountMax=2)
SSH_PROXY_HOST="${SSH_PROXY%:*}"
SSH_PROXY_PORT="${SSH_PROXY##*:}"
if nc -z -w 1 "$SSH_PROXY_HOST" "$SSH_PROXY_PORT" 2>/dev/null; then
  SSH_OPTS+=(-o "ProxyCommand=nc -X 5 -x $SSH_PROXY %h %p")
elif ! ssh "${SSH_OPTS[@]}" "$SSH_USER@$SERVER_IP" "true" 2>/dev/null; then
  SSH_OPTS+=(-o "ProxyCommand=nc -X 5 -x $SSH_PROXY %h %p")
fi

# Fast atomic-style upload without touching existing Nginx config (prevents /api/user/ proxy blink)
if ssh "${SSH_OPTS[@]}" "$SSH_USER@$SERVER_IP" "test -f /etc/nginx/sites-available/atlas.zhang.sarl && test -d /var/www/atlas"; then
  COPYFILE_DISABLE=1 tar -czf - -C "$ROOT/var/dist" . | ssh "${SSH_OPTS[@]}" "$SSH_USER@$SERVER_IP" 'sudo tar -xzf - -C /var/www/atlas && sudo chown -R www-data:www-data /var/www/atlas'
else
  bash "$DEPLOY_SCRIPT" atlas "$ROOT/var/dist"
fi

# Ensure /api/user/ reverse-proxy is always present when atlas-auth.service is active
ssh "${SSH_OPTS[@]}" "$SSH_USER@$SERVER_IP" 'bash -s' <<'REMOTE'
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
