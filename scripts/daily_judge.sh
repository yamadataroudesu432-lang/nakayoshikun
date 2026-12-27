#!/usr/bin/env bash
# 大引け後の答え合わせ（設計書 2.1・10.2）。cron などから平日 19:00（JST）に呼ぶ。
#   - まず collect --for judge で、抽出ロイド君の「ストップ予想 大引け後」（17:30 開始、jpxquote 込みで
#     2時間前後）が取った当日の jpxquote・日報を data/raw/<今日>/ に足す。終わっていなければ
#     最大 JUDGE_WAIT_MIN 分（既定200分 = 22:20 まで。erume の夜の配信が _JUDGED を 22:30 まで待つのに間に合う最後）待つ。
#     手で置く運用は COLLECT=0。
#   - 予想が無いパターンは飛ばす（--skip-missing。hold_1week は5営業日前の予想を答え合わせする）。休場日は3。
#   - 夜22時の配信（erume）に間に合うよう、jpxquote が終わりしだい流れる。
set -u
cd "$(dirname "$0")/.."
# Python は setup.sh が作った .venv を優先する（環境変数 PYTHON で変えられる）
if [ -z "${PYTHON:-}" ] && [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
PY="${PYTHON:-python3}"
DATE="${1:-$(TZ=Asia/Tokyo date +%F)}"
mkdir -p out
LOG="out/daily.log"
# 統合運転の日（T_N_E/連携/運転の札.json が今日の日付で期限内）は、この予約を見送る。日付を渡して手で流したときは見送らない。
if [ $# -eq 0 ]; then
  "${PY}" -m stoppred ticket >> "${LOG}" 2>&1
  if [ $? -eq 7 ]; then
    "${PY}" -m stoppred backup --daily >> "${LOG}" 2>&1
    exit 0
  fi
fi
if [ "${COLLECT:-1}" != "0" ]; then
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] collect --for judge ${DATE} 開始" >> "${LOG}"
  "${PY}" -m stoppred collect --for judge --date "${DATE}" --wait-min "${JUDGE_WAIT_MIN:-200}" >> "${LOG}" 2>&1
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] collect --for judge ${DATE} 終了コード $?" >> "${LOG}"
fi
# パターンは STRATEGIES（空白区切り、既定 "stop_next_day hold_1week long_term"）。終了コードは一番大きいもの。
code=0
for st in ${STRATEGIES:-stop_next_day hold_1week long_term}; do
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] judge ${DATE} ${st} 開始" >> "${LOG}"
  "${PY}" -m stoppred judge --date "${DATE}" --strategy "${st}" --skip-missing >> "${LOG}" 2>&1
  c=$?
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] judge ${DATE} ${st} 終了コード ${c}" >> "${LOG}"
  [ "${c}" -gt "${code}" ] && code=${c}
done
# 予想タイプの答え合わせ（決済日が来た分。日足はデータベースから読むのでファイルは読み直さない）。TYPES=0 なら流さない
if [ "${TYPES:-1}" != "0" ]; then
  "${PY}" -m stoppred types judge >> "${LOG}" 2>&1
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] types judge 終了コード $?" >> "${LOG}"
fi
# 記録と設定の控え（1日1回・10世代。config/control.toml の [backup]）。失敗しても終了コードには入れない
"${PY}" -m stoppred backup --daily >> "${LOG}" 2>&1
exit "${code}"
