#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:$PATH"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="daily"
NO_PUBLISH=0
NO_PUSH=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode)
      MODE="${2:-daily}"
      shift 2
      ;;
    --no-publish)
      NO_PUBLISH=1
      shift
      ;;
    --no-push)
      NO_PUSH=1
      shift
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

mkdir -p var
LOG="var/daily.log"
LOCKDIR="var/.run.lock"

if ! mkdir "$LOCKDIR" 2>/dev/null; then
  echo "[skip] $(date '+%Y-%m-%d %H:%M:%S') 已有任务在运行中 ($LOCKDIR)" >> "$LOG"
  exit 0
fi
trap 'rmdir "$LOCKDIR" 2>/dev/null || true' EXIT

NOTIFY_BIN="$HOME/.local/bin/notify"
notify_alert() {
  local title="$1"
  local body="$2"
  local url="${3:-}"
  if [[ -x "$NOTIFY_BIN" ]]; then
    "$NOTIFY_BIN" --channel alert --level warn --source VentureAtlas --allow-unconfigured \
      --title "$title" --body "$body" ${url:+--url "$url"} --url-label "检查本地服务" || true
  fi
}

check_wechrss_health() {
  local msg=""
  msg=$(python3 - <<'PY'
import json, urllib.request
try:
    raw = urllib.request.urlopen("http://127.0.0.1:8080/api/health", timeout=6).read().decode("utf-8", "replace")
    data = json.loads(raw)
    issue = (data.get("account_issue") or "").strip()
    cred_ok = bool((data.get("credentials") or {}).get("configured"))
    if not data.get("ok"):
        print("WechRss 健康检查返回异常: ok=false")
    elif not cred_ok:
        print("WechRss 微信读书凭据未配置或已失效，请重新扫码授权。")
    elif issue:
        print(f"WechRss 账号异常（{issue}），请打开微信读书确认或重新扫码。")
except Exception as exc:
    print(f"无法连接本地 WechRss (127.0.0.1:8080): {str(exc)[:120]}")
PY
)
  if [[ -n "$msg" ]]; then
    echo "[warn] $msg"
    notify_alert "投迹微信信源状态异常" "$msg" "http://127.0.0.1:8080/settings"
  fi
}

{
  echo "=== Venture Atlas ($MODE) started: $(date '+%Y-%m-%d %H:%M:%S') ==="
  check_wechrss_health

  case "$MODE" in
    daily)
      python3 radar.py collect --pages 2 || echo "[warn] collect had partial source failure"
      python3 radar.py screen --limit 160 --batch-size 10 --workers 3
      python3 radar.py enrich --limit 25 --workers 3
      python3 radar.py digest --period day --limit-periods 2
      if [[ "$NO_PUBLISH" -eq 0 ]]; then
        bash scripts/publish.sh
      else
        python3 radar.py export --out pilot/radar.html
      fi
      if [[ "$NO_PUSH" -eq 0 ]]; then
        python3 scripts/push_digest.py --period day
      fi
      python3 radar.py stats
      ;;
    weekly)
      python3 radar.py digest --period week --limit-periods 2
      if [[ "$NO_PUBLISH" -eq 0 ]]; then
        bash scripts/publish.sh
      else
        python3 radar.py export --out pilot/radar.html
      fi
      if [[ "$NO_PUSH" -eq 0 ]]; then
        python3 scripts/push_digest.py --period week
      fi
      ;;
    monthly)
      python3 radar.py digest --period month --limit-periods 2
      if [[ "$NO_PUBLISH" -eq 0 ]]; then
        bash scripts/publish.sh
      else
        python3 radar.py export --out pilot/radar.html
      fi
      if [[ "$NO_PUSH" -eq 0 ]]; then
        python3 scripts/push_digest.py --period month
      fi
      ;;
    *)
      echo "[error] Unsupported mode: $MODE" >&2
      exit 2
      ;;
  esac
  echo "=== Venture Atlas ($MODE) finished: $(date '+%Y-%m-%d %H:%M:%S') ==="
} >> "$LOG" 2>&1
