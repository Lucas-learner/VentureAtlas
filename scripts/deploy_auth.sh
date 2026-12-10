#!/usr/bin/env bash
set -euo pipefail

# Deploy lightweight zero-dependency atlas-auth.service (127.0.0.1:8531) to GCP VM
# and attach /api/user/ proxy into /etc/nginx/sites-available/atlas.zhang.sarl
# WITHOUT modifying /etc/nginx/sites-enabled/default or goalcal.zhang.sarl.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

ENV_FILE="${CF_ENV_FILE:-$HOME/.config/cloudflare/zhang-sarl.env}"
if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi
SERVER_HOST="${SERVER_IP:-136.69.187.27}"
SERVER_USER="${SSH_USER:-goalcaltest}"
SSH_KEY="${SSH_KEY:-/Users/macmini/projects/GoalCal/var/cloud/google/ssh}"
SSH_KNOWN_HOSTS="${SSH_KNOWN_HOSTS:-/Users/macmini/projects/GoalCal/var/cloud/google/known_hosts}"
PROXY_ADDR="${SSH_PROXY:-127.0.0.1:7897}"
RESEND_FROM="${RESEND_FROM:-投迹 Venture Atlas <noreply@atlas.zhang.sarl>}"

if [[ -z "${RESEND_API_KEY:-}" ]]; then
  echo "ERROR: 请先设置环境变量 RESEND_API_KEY（例如 RESEND_API_KEY=re_xxx bash scripts/deploy_auth.sh）" >&2
  exit 1
fi

SSH_OPTS=(-i "$SSH_KEY" -o "UserKnownHostsFile=$SSH_KNOWN_HOSTS" -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=8)
if ! ssh "${SSH_OPTS[@]}" "$SERVER_USER@$SERVER_HOST" "true" 2>/dev/null; then
  SSH_OPTS+=(-o "ProxyCommand=nc -X 5 -x $PROXY_ADDR %h %p")
fi

echo "==> 1. Uploading auth_server.py to /opt/atlas-auth/ ..."
ssh "${SSH_OPTS[@]}" "$SERVER_USER@$SERVER_HOST" "sudo mkdir -p /opt/atlas-auth /var/lib/atlas-auth /etc/atlas-auth && sudo chown -R $SERVER_USER:$SERVER_USER /opt/atlas-auth /var/lib/atlas-auth"
scp "${SSH_OPTS[@]}" "$ROOT/auth_server.py" "$SERVER_USER@$SERVER_HOST:/opt/atlas-auth/auth_server.py"

echo "==> 2. Writing /etc/atlas-auth/env (chmod 600) and systemd unit ..."
ssh "${SSH_OPTS[@]}" "$SERVER_USER@$SERVER_HOST" "RESEND_API_KEY='$RESEND_API_KEY' RESEND_FROM='$RESEND_FROM' bash -s" <<'REMOTE'
set -euo pipefail
sudo install -m 600 -o root -g root /dev/null /etc/atlas-auth/env
printf 'RESEND_API_KEY=%s\nRESEND_FROM=%s\nATLAS_AUTH_DB=/var/lib/atlas-auth/users.sqlite3\n' \
  "$RESEND_API_KEY" "$RESEND_FROM" | sudo tee /etc/atlas-auth/env >/dev/null
sudo chmod 600 /etc/atlas-auth/env

sudo tee /etc/systemd/system/atlas-auth.service >/dev/null <<'UNIT'
[Unit]
Description=VentureAtlas Lightweight Email OTP Auth & Watchlist Service
After=network.target

[Service]
Type=simple
User=goalcaltest
EnvironmentFile=/etc/atlas-auth/env
ExecStart=/usr/bin/python3 /opt/atlas-auth/auth_server.py --host 127.0.0.1 --port 8531 --db /var/lib/atlas-auth/users.sqlite3
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable --now atlas-auth.service
sudo systemctl restart atlas-auth.service
sleep 1
curl -fsS http://127.0.0.1:8531/api/user/health
echo ""
REMOTE

echo "==> 3. Ensuring /api/user/ reverse-proxy inside /etc/nginx/sites-available/atlas.zhang.sarl ..."
ssh "${SSH_OPTS[@]}" "$SERVER_USER@$SERVER_HOST" 'bash -s' <<'REMOTE'
set -euo pipefail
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
if idx == -1:
    raise SystemExit("Invalid nginx config")
p.write_text(txt[:idx] + snippet + txt[idx:], encoding="utf-8")
PY
fi
sudo nginx -t
sudo systemctl reload nginx
REMOTE

echo "==> 4. Verifying live HTTPS endpoints ..."
curl -fsS https://atlas.zhang.sarl/api/user/health
echo ""
curl -fsS https://goalcal.zhang.sarl/_goalcal/health
echo ""
echo "atlas-auth deployed successfully!"
