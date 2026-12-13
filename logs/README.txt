仲良し君のログ（start_all.bat・stop_all.bat・health_check.bat・setup.bat が書く）

  launcher.log     起動・終了・チェックの記録（日時・何を・どの Python で・成功／失敗・エラーと対処）。1 MB で回して5世代まで
  watch.out.log    自動読み込みが落ちたときの Python のエラー
  gui.out.log      メイン画面が落ちたときの Python のエラー
  実行中ログ.log   メイン画面の「実行中ログ」（いま何をしているかを時刻つきの日本語で）。1 MB で回して3世代まで
  run\*.json       いま起動しているものの記録（PID と作られた時刻。二重起動の防止と、安全に止めるため）

自動読み込みそのものの記録は out\watch.log、毎日の自動実行は out\daily.log、セットアップは out\setup.log。
パスワード・API キーなどの秘密は書かない。
