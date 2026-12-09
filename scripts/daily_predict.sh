#!/usr/bin/env bash
# 毎朝の予想（設計書 2.1・10.2）。cron などから平日 6:00（JST）に呼ぶ。
#   - 予想する日は JST の今日。休場日なら stoppred が終了コード3で何もしない。
#   - data/raw/<今日>/_READY が来るまで最大 WAIT_MIN 分（既定30分）待ってから predict を流す。
#   - EXTRACTOR_OUTPUT に抽出roid君1号の output フォルダを書いておくと、待つ間 1分ごとに
#     `python -m stoppred collect` で前営業日の大引け後と今朝の取得を data/raw/<今日>/ に集め、
#     必須がそろった時点で _READY を置く（手作業の zip が要らなくなる）。
#   - 終了コードは stoppred のもの（0 正常 / 1 欠落 / 2 日付照合 / 3 休場 / 4 候補不足 / 5 レイアウト）。
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
DATE="${1:-$(TZ=Asia/Tokyo date +%F)}"
WAIT_MIN="${WAIT_MIN:-30}"
RAW="data/raw/${DATE}"
mkdir -p out
LOG="out/daily.log"

collect() {
  [ -n "${EXTRACTOR_OUTPUT:-}" ] || return 0
  "${PY}" -m stoppred collect --src "${EXTRACTOR_OUTPUT}" --date "${DATE}" >> "${LOG}" 2>&1
}

waited=0
collect
while [ ! -f "${RAW}/_READY" ] && [ "${waited}" -lt "${WAIT_MIN}" ]; do
  sleep 60
  waited=$((waited + 1))
  collect
done

# パターンは STRATEGIES（空白区切り、既定 "stop_next_day hold_1week"）。終了コードは一番大きいもの。
code=0
for st in ${STRATEGIES:-stop_next_day hold_1week}; do
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] predict ${DATE} ${st} 開始（_READY 待ち ${waited} 分）" >> "${LOG}"
  "${PY}" -m stoppred predict --date "${DATE}" --strategy "${st}" >> "${LOG}" 2>&1
  c=$?
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] predict ${DATE} ${st} 終了コード ${c}" >> "${LOG}"
  [ "${c}" -gt "${code}" ] && code=${c}
done
exit "${code}"
