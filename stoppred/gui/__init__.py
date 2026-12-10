"""メイン画面（python -m stoppred gui）。Windows は main.bat をダブルクリックすると開く。

予想・答え合わせ・較正・休場日カレンダー・セットアップをボタンで流し、
入力データ（data/raw/<日付>/ と _READY）・出力（_DONE / _JUDGED・status.json・run.log）・
予想の20銘柄（提供スペースと同じ並び）を目で見て確かめるための画面。

  - state.py: 画面に出す中身を集める（tkinter を使わない。テストはここ）
  - app.py:   画面そのもの（Python 標準の tkinter。追加のインストールは要らない）

ボタンは `python -m stoppred <コマンド>` を別プロセスで流すだけで、コマンドと同じ結果になる。
毎日の自動実行（scripts/daily_*）とは独立に動き、どちらから流しても同じフォルダに書く。
"""
from __future__ import annotations

from pathlib import Path


def main(root: str | Path | None = None, date: str | None = None) -> int:
    from stoppred.gui.app import run
    return run(root, date)
