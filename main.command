#!/bin/bash
# macOS でダブルクリックするメイン画面（中身は main.sh）。先に setup.command を1回実行しておく。
cd "$(dirname "$0")" || exit 1
bash ./main.sh "$@"
rc=$?
if [ "$rc" != "0" ]; then
  echo
  read -n 1 -s -r -p "何かキーを押すと閉じます"
  echo
fi
exit "$rc"
