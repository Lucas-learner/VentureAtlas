#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:$PATH"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SINCE="${1:-2026-01-01}"
WORKERS="${WORKERS:-3}"
MAX_PAGES="${MAX_PAGES:-120}"
SKIP_COLLECT="${SKIP_COLLECT:-0}"
export ATLAS_LLM_PROVIDER="${ATLAS_LLM_PROVIDER:-codex}"
LOG_FILE="$ROOT/var/backfill_cn_2026.log"
LOCK_DIR="$ROOT/var/.run.lock"

mkdir -p "$ROOT/var"

if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "[$(date '+%F %T')] 已有运行中的投迹任务 ($LOCK_DIR)，本次中文补跑退出。" | tee -a "$LOG_FILE"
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

log "=== 启动 2026 中文数据纯白嫖补跑 (provider=$ATLAS_LLM_PROVIDER, since=$SINCE, workers=$WORKERS, max_pages=$MAX_PAGES) ==="

if [[ "$SKIP_COLLECT" != "1" ]]; then
  log "[1/5] 开始回溯采集 4 个中文核心信源（投资界 AI / 硬科技 / 极客公园 API / 爱范儿）..."
  python3 -u radar.py collect \
    --since "$SINCE" \
    --cn-backfill-only \
    --max-pages "$MAX_PAGES" 2>&1 | tee -a "$LOG_FILE" || log "提示：部分中文源在翻页终点停止，已记录并继续。"
fi

log "[2/5] 使用 $ATLAS_LLM_PROVIDER 分批粗筛 (screen)..."
while true; do
  before="$(count_pending)"
  if [[ "$before" -le 0 ]]; then
    log "粗筛完成：pending=0"
    break
  fi
  log "粗筛进度：剩余 pending=$before"
  python3 -u radar.py screen --limit 120 --batch-size 12 --workers "$WORKERS" 2>&1 | tee -a "$LOG_FILE" || true
  after="$(count_pending)"
  if [[ "$after" -ge "$before" ]]; then
    log "粗筛无净进展（大概率 Codex 5h 额度已达上限，剩余 pending=${after}），安全停止等待重置后使用 SKIP_COLLECT=1 续跑。"
    if command -v notify >/dev/null 2>&1; then
      notify --level warn --source VentureAtlas --title "投迹 · 中文补跑暂停（Codex 额度触限）" \
        --body "当前剩余 pending=${after}，可使用重置卡或等待 5h 刷新后运行 SKIP_COLLECT=1 bash scripts/backfill_cn_2026.sh 断点续跑。" --allow-unconfigured || true
    fi
    exit 0
  fi
done

log "[3/5] 使用 $ATLAS_LLM_PROVIDER 分批精读入库 (enrich)..."
while true; do
  before="$(count_unenriched)"
  if [[ "$before" -le 0 ]]; then
    log "精读完成：unenriched_keep=0"
    break
  fi
  log "精读进度：剩余待精读=$before"
  python3 -u radar.py enrich --limit 45 --workers "$WORKERS" 2>&1 | tee -a "$LOG_FILE" || true
  after="$(count_unenriched)"
  if [[ "$after" -ge "$before" ]]; then
    log "精读无净进展（大概率 Codex 5h 额度已达上限，剩余 unenriched=${after}），先导出已入库成果并安全停止。"
    bash "$ROOT/scripts/publish.sh" 2>&1 | tee -a "$LOG_FILE" || true
    if command -v notify >/dev/null 2>&1; then
      notify --level warn --source VentureAtlas --title "投迹 · 中文补跑阶段性发布（Codex 额度触限）" \
        --url "https://atlas.zhang.sarl/" \
        --body "已先将本轮新入库项目发布上线；剩余待精读 ${after} 条，重置/刷新额度后运行 SKIP_COLLECT=1 bash scripts/backfill_cn_2026.sh 继续。" --allow-unconfigured || true
    fi
    exit 0
  fi
done

log "[4/5] 刷新有新增项目的月报与周报（脏检查自动跳过未变期数）..."
python3 -u radar.py digest --period month --limit-periods 14 --skip-existing 2>&1 | tee -a "$LOG_FILE"
python3 -u radar.py digest --period week --limit-periods 60 --skip-existing 2>&1 | tee -a "$LOG_FILE"

log "[5/5] 发布新版至 https://atlas.zhang.sarl/ ..."
bash "$ROOT/scripts/publish.sh" 2>&1 | tee -a "$LOG_FILE"

SUMMARY="$(python3 - <<'PY'
import sqlite3, radar
c = sqlite3.connect("var/radar.sqlite3")
p = radar.build_export_payload(c, mode="public")
cn_p = sum(1 for x in p["projects"] if x["market"] == "中国")
cn_f = sum(1 for e in p["funding"]["events"] if e["market"] == "中国")
print(f"总项目 {len(p['projects'])} 家（中国 {cn_p} 家）｜去重融资 {len(p['funding']['events'])} 笔（中国 {cn_f} 笔）")
PY
)"
log "=== 2026 中文补跑全部完成：$SUMMARY ==="
if command -v notify >/dev/null 2>&1; then
  notify --level ok --source VentureAtlas --title "投迹 · 2026 中文数据补跑完成" --url "https://atlas.zhang.sarl/" --body "$SUMMARY" --allow-unconfigured || true
fi
