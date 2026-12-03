#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/media/nelson/work-disk/yunxu_monitor_hsinchugov"
LOG_DIR="${PROJECT_DIR}/data/logs"
LOG_FILE="${LOG_DIR}/cron.log"

mkdir -p "${LOG_DIR}"

{
  echo "=== [$(date '+%Y-%m-%d %H:%M:%S %Z')] Starting yunxu-monitor daily sync ==="
  cd "${PROJECT_DIR}"
  .venv/bin/yunxu-monitor sync --pages 1
  .venv/bin/yunxu-monitor analyze --use-llm
  .venv/bin/yunxu-monitor report --days 30
  echo "=== [$(date '+%Y-%m-%d %H:%M:%S %Z')] Completed successfully ==="
} >> "${LOG_FILE}" 2>&1
