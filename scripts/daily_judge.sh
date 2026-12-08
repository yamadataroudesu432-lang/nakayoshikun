#!/usr/bin/env bash
# 大引け後の答え合わせ（設計書 2.1・10.2）。cron などから平日 16:00（JST）に呼ぶ。
#   - 当日分の jpxquote（大引け後）が data/raw/<今日>/ に入っている前提。
#   - 予想が無いパターンは飛ばす（--skip-missing。hold_1week は5営業日前の予想を答え合わせする）。休場日は3。
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
DATE="${1:-$(TZ=Asia/Tokyo date +%F)}"
mkdir -p out
LOG="out/daily.log"
# パターンは STRATEGIES（空白区切り、既定 "stop_next_day hold_1week"）。終了コードは一番大きいもの。
code=0
for st in ${STRATEGIES:-stop_next_day hold_1week}; do
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] judge ${DATE} ${st} 開始" >> "${LOG}"
  "${PY}" -m stoppred judge --date "${DATE}" --strategy "${st}" --skip-missing >> "${LOG}" 2>&1
  c=$?
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] judge ${DATE} ${st} 終了コード ${c}" >> "${LOG}"
  [ "${c}" -gt "${code}" ] && code=${c}
done
exit "${code}"
