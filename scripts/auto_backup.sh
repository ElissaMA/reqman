#!/usr/bin/env bash
# 兼容旧 cron/文档入口：实际备份与清理统一由 db.sh 完成。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "${SCRIPT_DIR}/db.sh" backup
