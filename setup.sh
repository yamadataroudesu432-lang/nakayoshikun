#!/usr/bin/env bash
# 仲良し君 一括セットアップ（macOS / Linux）。`bash setup.sh` で初期設定が全部終わる（macOS は setup.command をダブルクリックでも可）。
#   1. Python 3.11 以上を探す
#   2. .venv（このフォルダ専用の Python 環境）を作り、足りないときだけ pandas・openpyxl・xlrd・Pillow・pytest を入れる
#      （入っている物を無条件にアップグレード・入れ直しはしない。pip 自体もアップグレードしない）
#   3. python -m stoppred setup を流す（フォルダ・休場日カレンダー・抽出ロイド君の場所・crontab への登録・動作確認）
# 引数に抽出ロイド君のフォルダを渡すとその場所を使う。--no-schedule などのオプションはそのまま setup に渡す。
# 何度実行してもよい。時刻は config/setup.toml。
set -u
cd "$(dirname "$0")"
echo "=============================================="
echo "  仲良し君 一括セットアップ"
echo "=============================================="

PY=""
# 画面（tkinter）が使える Python を先に選ぶ。どれにも無ければ 3.11 以上の最初の物（画面以外は動く）
for want_tk in 1 0; do
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      if [ "$want_tk" = 1 ] && ! "$c" -c 'import tkinter' >/dev/null 2>&1; then
        continue
      fi
      PY="$c"
      break 2
    fi
  done
done
if [ -z "${PY}" ]; then
  echo "✗ Python 3.11 以上が見つかりません。"
  echo "  macOS: https://www.python.org/downloads/ から Python 3.12 を入れる（または brew install python@3.12）"
  echo "  Linux: sudo apt install python3.12 python3.12-venv など"
  echo "  入れたら、もう一度 setup を実行してください。"
  exit 1
fi
echo "✓ Python: $(command -v "${PY}")"

if [ ! -x .venv/bin/python ]; then
  echo "  .venv（このフォルダ専用の Python 環境）を作っています…"
  "${PY}" -m venv .venv || { echo "✗ .venv を作れませんでした（Linux は python3-venv を入れる）"; exit 1; }
fi
if ! .venv/bin/python -c 'import tkinter' >/dev/null 2>&1; then
  echo "⚠ この .venv の Python には tkinter（画面の部品）がありません。メイン画面は開けません（予想などのコマンドは動きます）"
  echo "  Linux: sudo apt install python3-tk（Python の版に合う物）を入れ、.venv を消して setup をもう一度"
fi
mkdir -p logs
# 足りないときだけ入れる（setup.bat と同じ。入っている物を無条件にアップグレード・入れ直しはしない）
if .venv/bin/python -m stoppred.tools.launcher deps --quiet >/dev/null 2>&1 && .venv/bin/python -c 'import pytest' >/dev/null 2>&1; then
  echo "✓ 必要なライブラリはそろっています（入れ直しはしません）"
else
  echo "  足りないライブラリ（pandas・openpyxl・xlrd・Pillow・pytest のうち無い物）を入れています…"
  .venv/bin/python -m pip install --disable-pip-version-check -q -e ".[dev]" \
    || { echo "✗ ライブラリを入れられませんでした。インターネットにつながっているか確かめてください"; exit 1; }
  echo "✓ ライブラリを入れました"
fi
# ドラッグ＆ドロップの部品（任意）。無いときだけ入れる。入れられなくても続ける
.venv/bin/python -c "import tkinterdnd2" >/dev/null 2>&1 \
  || .venv/bin/python -m pip install --disable-pip-version-check -q "tkinterdnd2>=0.4" \
  || echo "⚠ tkinterdnd2 を入れられませんでした（メイン画面の左下はクリックで選ぶ形で使えます）"

export PYTHONUTF8=1
if [ $# -gt 0 ] && [ -d "$1" ]; then
  .venv/bin/python -m stoppred setup --extractor-out "$1"
else
  .venv/bin/python -m stoppred setup "$@"
fi
