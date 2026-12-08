#!/usr/bin/env bash
# 大引け後の答え合わせ（設計書 2.1・10.2）。cron などから平日 16:00（JST）に呼ぶ。
#   - 当日分の jpxquote（大引け後）が data/raw/<今日>/ に入っている前提。
#   - 予想（out/<今日>/stop_next_day/predict.json）が無ければ終了コード1。休場日は3。
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
DATE="${1:-$(TZ=Asia/Tokyo date +%F)}"
mkdir -p out
LOG="out/daily.log"
echo "[$(TZ=Asia/Tokyo date '+%F %T')] judge ${DATE} 開始" >> "${LOG}"
"${PY}" -m stoppred judge --date "${DATE}" >> "${LOG}" 2>&1
code=$?
echo "[$(TZ=Asia/Tokyo date '+%F %T')] judge ${DATE} 終了コード ${code}" >> "${LOG}"
exit "${code}"
