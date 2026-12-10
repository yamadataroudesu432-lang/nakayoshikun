#!/bin/bash
# macOS でダブルクリックする一括セットアップ（中身は setup.sh）。
cd "$(dirname "$0")" || exit 1
bash ./setup.sh "$@"
rc=$?
echo
read -n 1 -s -r -p "何かキーを押すと閉じます"
echo
exit "$rc"
