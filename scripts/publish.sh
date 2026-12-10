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
