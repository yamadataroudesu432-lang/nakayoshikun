#!/usr/bin/env bash
# 毎朝の予想（設計書 2.1・10.2）。cron などから平日 6:00（JST）に呼ぶ。
#   - 予想する日は JST の今日。休場日なら stoppred が終了コード3で何もしない。
#   - data/raw/<今日>/_READY が来るまで最大 WAIT_MIN 分（既定30分）待ってから predict を流す。
#   - 終了コードは stoppred のもの（0 正常 / 1 欠落 / 2 日付照合 / 3 休場 / 4 候補不足 / 5 レイアウト）。
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
DATE="${1:-$(TZ=Asia/Tokyo date +%F)}"
WAIT_MIN="${WAIT_MIN:-30}"
RAW="data/raw/${DATE}"
mkdir -p out
LOG="out/daily.log"

waited=0
while [ ! -f "${RAW}/_READY" ] && [ "${waited}" -lt "${WAIT_MIN}" ]; do
  sleep 60
  waited=$((waited + 1))
done

echo "[$(TZ=Asia/Tokyo date '+%F %T')] predict ${DATE} 開始（_READY 待ち ${waited} 分）" >> "${LOG}"
"${PY}" -m stoppred predict --date "${DATE}" >> "${LOG}" 2>&1
code=$?
echo "[$(TZ=Asia/Tokyo date '+%F %T')] predict ${DATE} 終了コード ${code}" >> "${LOG}"
exit "${code}"
