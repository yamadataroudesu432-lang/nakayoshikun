#!/usr/bin/env bash
# 週1回の較正（cron から土曜 9:00 に呼ぶ。setup.sh が登録する）。
# 到達率表の更新案（out/calibrate_*.toml）と比較表を出すだけで、設定は書き換えない。
set -u
cd "$(dirname "$0")/.."
if [ -z "${PYTHON:-}" ] && [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
PY="${PYTHON:-python3}"
mkdir -p out
LOG="out/daily.log"
echo "[$(TZ=Asia/Tokyo date '+%F %T')] calibrate 開始" >> "${LOG}"
"${PY}" -m stoppred calibrate >> "${LOG}" 2>&1
c=$?
echo "[$(TZ=Asia/Tokyo date '+%F %T')] calibrate 終了コード ${c}" >> "${LOG}"
exit "${c}"
