#!/usr/bin/env bash
# 毎朝の予想（設計書 2.1・10.2・11.1）。cron などから平日 6:00（JST）に呼ぶ。
#   - 予想する日は JST の今日。休場日なら stoppred が終了コード3で何もしない。
#   - まず collect で、抽出ロイド君の取得記録（output/manifest/）から data/raw/<今日>/ を作る。
#     抽出ロイド君の「ストップ予想 予想直前」が終わっていなければ最大 WAIT_MIN 分（既定30分）待つ。
#     抽出ロイド君を使わず手でファイルを置く運用は COLLECT=0（collect を飛ばし、ファイルを書き終わるのを待つ）。
#   - 手でそろえたフォルダ（必須がそろっていて collect.json が無い）は collect が触らない。
#   - ALLOW_MISSING=1 なら、必須データが足りなくても代用して予想する（predict --allow-missing。信用度が下がる）。
#   - 終了コードは stoppred のもの（0 正常 / 1 欠落 / 2 日付照合 / 3 休場 / 4 候補不足 / 5 レイアウト）。
set -u
cd "$(dirname "$0")/.."
# Python は setup.sh が作った .venv を優先する（環境変数 PYTHON で変えられる）
if [ -z "${PYTHON:-}" ] && [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
PY="${PYTHON:-python3}"
DATE="${1:-$(TZ=Asia/Tokyo date +%F)}"
WAIT_MIN="${WAIT_MIN:-30}"
mkdir -p out
LOG="out/daily.log"
# 統合運転の日（T_N_E/連携/運転の札.json が今日の日付で期限内）は、この予約を見送る。日付を渡して手で流したときは見送らない。
if [ $# -eq 0 ]; then
  "${PY}" -m stoppred ticket >> "${LOG}" 2>&1
  [ $? -eq 7 ] && exit 0
fi
SECONDS=0

# 休場日カレンダーに今年・来年が無ければ足す（年が変わったとき用。入っていれば何もしない）
"${PY}" -m stoppred calendar --quiet >> "${LOG}" 2>&1

if [ "${COLLECT:-1}" != "0" ]; then
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] collect ${DATE} 開始" >> "${LOG}"
  "${PY}" -m stoppred collect --date "${DATE}" --wait-min "${WAIT_MIN}" >> "${LOG}" 2>&1
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] collect ${DATE} 終了コード $?" >> "${LOG}"
fi

# 残りの時間だけデータを待つ（手で置く運用・collect が待ち切れなかったとき）
waited=$((SECONDS / 60))
# collect が集め終わったか、手で置いたファイルを書き終わって必須がそろっていれば進む（どの書き方の日付フォルダでも）
while ! "${PY}" -m stoppred readiness --date "${DATE}" --start-ok >/dev/null 2>&1 \
      && [ "${waited}" -lt "${WAIT_MIN}" ]; do
  sleep 60
  waited=$((waited + 1))
done

# パターンは STRATEGIES（空白区切り、既定 "stop_next_day hold_1week long_term"）。終了コードは一番大きいもの。
code=0
AM=""
[ "${ALLOW_MISSING:-0}" = "1" ] && AM="--allow-missing"
for st in ${STRATEGIES:-stop_next_day hold_1week long_term}; do
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] predict ${DATE} ${st} 開始（データ待ち ${waited} 分）" >> "${LOG}"
  "${PY}" -m stoppred predict --date "${DATE}" --strategy "${st}" ${AM} >> "${LOG}" 2>&1
  c=$?
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] predict ${DATE} ${st} 終了コード ${c}" >> "${LOG}"
  [ "${c}" -gt "${code}" ] && code=${c}
done
# 予想タイプ（一覧の全タイプ。config/predict_types.toml）を全部流して残す。TYPES=0 なら流さない。終了コードには入れない
if [ "${TYPES:-1}" != "0" ]; then
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] types run ${DATE} 開始" >> "${LOG}"
  "${PY}" -m stoppred types run --date "${DATE}" >> "${LOG}" 2>&1
  echo "[$(TZ=Asia/Tokyo date '+%F %T')] types run ${DATE} 終了コード $?" >> "${LOG}"
fi
exit "${code}"
