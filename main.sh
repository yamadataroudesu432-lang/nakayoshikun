#!/usr/bin/env bash
# 仲良し君 メイン画面（macOS / Linux）。`bash main.sh` で操作画面が開く（macOS は main.command をダブルクリックでも可）。
# 中身は python -m stoppred gui（Python 標準の tkinter）。先に setup.sh（setup.command）を1回実行しておく。
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "✗ まだ初期設定がされていません。先に bash setup.sh（macOS は setup.command）を実行してください。"
  exit 1
fi
if ! .venv/bin/python -c "import tkinter" 2>/dev/null; then
  echo "✗ この Python には画面の部品（tkinter）が入っていません。"
  echo "  macOS: python.org の Python 3.12 を入れる（Homebrew なら brew install python-tk@3.12）"
  echo "  Linux: sudo apt install python3-tk など"
  echo "  入れたら .venv を消して setup をもう一度実行してください。"
  exit 1
fi
export PYTHONUTF8=1
exec .venv/bin/python -m stoppred gui "$@"
