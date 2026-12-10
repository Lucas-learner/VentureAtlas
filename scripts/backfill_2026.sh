#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:$PATH"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SINCE="${1:-2026-01-01}"
WORKERS="${WORKERS:-6}"
MAX_PAGES="${MAX_PAGES:-400}"
MIN_HN_POINTS="${MIN_HN_POINTS:-30}"
SKIP_COLLECT="${SKIP_COLLECT:-0}"
LOG_FILE="$ROOT/var/backfill_2026.log"
LOCK_DIR="$ROOT/var/.run.lock"

mkdir -p "$ROOT/var"

if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "[$(date '+%F %T')] 已有运行中的投迹任务 ($LOCK_DIR)，本次补跑退出。" | tee -a "$LOG_FILE"
  exit 1
fi
cleanup() { rmdir "$LOCK_DIR" 2>/dev/null || true; }
trap cleanup EXIT

log() {
  echo "[$(date '+%F %T')] $*" | tee -a "$LOG_FILE"
}

count_pending() {
  python3 -c "import sqlite3; c=sqlite3.connect('var/radar.sqlite3'); print(c.execute(\"SELECT COUNT(*) FROM raw_items WHERE triage_status='pending'\").fetchone()[0])"
}

count_unenriched() {
  python3 -c "import sqlite3; c=sqlite3.connect('var/radar.sqlite3'); print(c.execute(\"SELECT COUNT(*) FROM raw_items r WHERE r.triage_status='keep' AND NOT EXISTS (SELECT 1 FROM signals s WHERE s.raw_url=r.url)\").fetchone()[0])"
}

log "=== 启动 2026 历史补跑 (since=$SINCE, workers=$WORKERS, max_pages=$MAX_PAGES, min_hn_points=$MIN_HN_POINTS) ==="

if [[ "$SKIP_COLLECT" != "1" ]]; then
  log "[1/5] 开始按日期回溯采集核心信源..."
  python3 -u radar.py collect \
    --since "$SINCE" \
    --backfill-only \
    --max-pages "$MAX_PAGES" \
    --min-hn-points "$MIN_HN_POINTS" 2>&1 | tee -a "$LOG_FILE" || log "提示：部分信源在翻页终点返回错误，已记录并继续。"
fi

log "[2/5] 开始分批 LLM 粗筛 (screen)..."
while true; do
  before="$(count_pending)"
  if [[ "$before" -le 0 ]]; then
    log "粗筛完成：pending=0"
    break
  fi
  log "粗筛进度：剩余 pending=$before"
  python3 -u radar.py screen --limit 400 --batch-size 12 --workers "$WORKERS" 2>&1 | tee -a "$LOG_FILE" || true
  after="$(count_pending)"
  if [[ "$after" -ge "$before" ]]; then
    log "粗筛本轮无净进展 (pending=$after)，停止粗筛循环以免死循环。"
    break
  fi
done

log "[3/5] 开始分批精读与实体归并 (enrich)..."
while true; do
  before="$(count_unenriched)"
  if [[ "$before" -le 0 ]]; then
    log "精读完成：unenriched_keep=0"
    break
  fi
  log "精读进度：剩余待精读=$before"
  python3 -u radar.py enrich --limit 100 --workers "$WORKERS" 2>&1 | tee -a "$LOG_FILE" || true
  after="$(count_unenriched)"
  if [[ "$after" -ge "$before" ]]; then
    log "精读本轮无净进展 (remaining=$after)，停止精读循环以免死循环。"
    break
  fi
done

log "[4/5] 补齐历史周报与月报（跳过已有期数，并刷新最新 1 期）..."
python3 -u radar.py digest --period month --limit-periods 14 --skip-existing 2>&1 | tee -a "$LOG_FILE"
python3 -u radar.py digest --period week --limit-periods 60 --skip-existing 2>&1 | tee -a "$LOG_FILE"
python3 -u radar.py digest --period month --limit-periods 1 2>&1 | tee -a "$LOG_FILE"
python3 -u radar.py digest --period week --limit-periods 1 2>&1 | tee -a "$LOG_FILE"

log "[5/5] 导出静态包并发布至 https://atlas.zhang.sarl/ ..."
bash "$ROOT/scripts/publish.sh" 2>&1 | tee -a "$LOG_FILE"

SUMMARY="$(python3 - <<'PY'
import sqlite3
c = sqlite3.connect("var/radar.sqlite3")
raw = c.execute("SELECT COUNT(*) FROM raw_items").fetchone()[0]
proj = c.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
sig = c.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
fund = c.execute("SELECT COUNT(*) FROM signals WHERE funding_json IS NOT NULL AND funding_json NOT IN ('', '{}')").fetchone()[0]
wks = c.execute("SELECT COUNT(*) FROM digests WHERE period_type='week'").fetchone()[0]
mths = c.execute("SELECT COUNT(*) FROM digests WHERE period_type='month'").fetchone()[0]
print(f"原始条目 {raw} 条｜入库项目 {proj} 个｜信号 {sig} 条（含融资 {fund} 笔）｜周报 {wks} 期 / 月报 {mths} 期")
PY
)"
log "=== 2026 历史补跑全部完成：$SUMMARY ==="

if command -v notify >/dev/null 2>&1; then
  notify --level ok --title "投迹 · 2026 全年数据补跑完成" --url "https://atlas.zhang.sarl/" --body "$SUMMARY" --allow-unconfigured || true
fi
