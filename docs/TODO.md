# 未完了事項（TODO）

終わったら行を消さずに「済」と日付・PR を書く。新しく見つけたら下に足す。

| ID | やること | 根拠 | 担当 | 状態 |
|---|---|---|---|---|
| TD-01 | PR #62 をレビューしてマージするか決める | GitHub の開いている PR | ユーザー | 済（2026-12-13 19:48、PR #66 と同時にマージ） |
| TD-02 | PR #63 を #62 の後にマージするか決める（erume の画像フォルダの形・予想タイプの付記の意味の確認を含む） | PR #63 の本文 | ユーザー | 済（#63 は閉じ、中身は #66 で入った。画像の名前は erume に合わせた。付記「3・1・no」は意味が分からないので反映しないと決めた） |
| TD-03 | #62・#63 が入ったら、この docs/ の資料を直す（PROJECT_STATUS の表に対象の資料あり） | PROJECT_RULES.md | 開発 | 済（2026-12-13、PR #65 で main `91c86e6` に合わせた） |
| TD-04 | Windows 実機で RELEASE_CHECKLIST の Windows の項目を通し、TEST_REPORT に結果を書く | KI-08 | ユーザー（実機が要る） | 一部済（2026-12-22〜23。TEST_REPORT 11章 G。11章 W で T_N_E・monitor.bat・エラー時の一時停止も確認。残りはショートカット・erume への配信） |
| TD-05 | KI-01〜KI-07 の小さな食い違いを直すか決める（テストの skip・setup.sh・説明文の Pillow・errorcodes の説明・health_check の説明・odfpy） | KNOWN_ISSUES.md | 開発 | 済（2026-12-13・PR #67。KI-01〜07 のうち直せるものを直した） |
| TD-06 | release/ の古い zip（20261212）をどうするか決める | KI-10 | ユーザー | 未 |
| TD-07 | 次に配布するときにバージョンを上げ、CHANGELOG の「未リリース」を版の節に移す | PROJECT_RULES.md | 開発 | 済（2026-12-20 に 0.2.0＝PR #88、2026-12-22 に 0.3.0＝PR #91、2026-12-28 に 0.4.0・0.5.0・0.6.0・0.6.1・0.6.2・0.6.3、2027-01-01 に 0.7.0。次の配布でも同じ手順） |
| TD-08 | hold_1week・long_term の閾値と補助スコアの加点幅の見直し（記録がたまってから） | KI-11 | 開発・ユーザー | 未 |
| TD-09 | docs/ の管理資料を追加（この作業） | 2026-12-13 のユーザーの指示書 | Claude | 済（PR #65） |
| TD-10 | 見つけた問題を別の作業で直したら、その PR の中で資料も直す: [KNOWN_ISSUES.md](KNOWN_ISSUES.md) の行の「状態」を「対応済み（日付・PR）」にする（行は消さない）／[TEST_REPORT.md](TEST_REPORT.md) にその修正を確かめた結果（FAIL だった T-xx・R-xx を流し直した結果）を1行足す／[CHANGELOG.md](CHANGELOG.md) の「未リリース」に PR を足す／[CHANGE_IMPACT.md](CHANGE_IMPACT.md) の変更の記録に1行／[PROJECT_STATUS.md](PROJECT_STATUS.md) の既知の問題の件数を直す。ほかに直す資料は下の表のとおり | 2026-12-13 R「任せる！やり切れ」のあと、問題の修正は別の作業で進めると決まった。[PROJECT_RULES.md](PROJECT_RULES.md) | 修正する人 | 済（PR #67 で、この手順どおり資料を直した。次からの修正も同じ手順で） |
| TD-11 | KI-01・KI-02（テストが tkinter の無い環境・Tk 9.0 で落ちる）が直ったら、TEST_REPORT の T-01・T-02・T-05 を流し直した結果と DEVELOPMENT.md のテストの説明を直す | KI-01・KI-02 | 修正する人 | 済（2026-12-13・PR #67。TEST_REPORT 9章 U-02・U-06、DEVELOPMENT.md） |
| TD-12 | KI-03（setup.sh が毎回 pip を上げる）・KI-06（health_check がフォルダを作る）・KI-15（main.bat で開いた画面を start_all/stop_all が見つけない）が直ったら、USER_MANUAL 3章・TROUBLESHOOTING・SPECIFICATION 9章・ARCHITECTURE 2章・BACKUP_RESTORE 2章の注意書きと TEST_REPORT の R-27・R-28 を直す | KI-03・KI-06・KI-15 | 修正する人 | 済（2026-12-13・PR #67。USER_MANUAL 3章・TROUBLESHOOTING・SPECIFICATION 9章・ARCHITECTURE 2章・BACKUP_RESTORE 2章・TEST_REPORT 9章 U-03・U-04） |
| TD-13 | KI-18（別スレッドから tkinter を呼ぶ）が直ったら、TEST_REPORT の T-04 を流し直した結果と FILE_REFERENCE の gui/app.py の注意書きを直す | KI-18 | 修正する人 | 済（2026-12-13・PR #67。TEST_REPORT 9章 U-08・FILE_REFERENCE） |
| TD-14 | KI-04・KI-05・KI-07・KI-13・KI-16・KI-17（依存・説明の食い違い、SQLite の古い日）が直ったら、DEPENDENCIES（odfpy・Pillow）・FILE_REFERENCE（errorcodes.py）・CONFIGURATION・DATABASE・BACKUP_RESTORE・TEST_REPORT の C-01 を直す | KI-04・05・07・13・16・17 | 修正する人 | 一部済（2026-12-13・PR #67。KI-04・05・07・16 を直し、DEPENDENCIES・FILE_REFERENCE・CONFIGURATION・DATABASE・BACKUP_RESTORE を直した。KI-17 は元の画像が要るのでユーザーの判断待ち） |
| TD-15 | KI-09（版を上げていない）・KI-10（古い zip）を片づけたら、VERSION・CHANGELOG（未リリースを版の節へ）・RELEASE_NOTES・RELEASE_CHECKLIST を直す | KI-09・KI-10 | 開発・ユーザー | 一部済み（2026-12-20・PR #88: KI-09 の分＝VERSION・CHANGELOG・RELEASE_NOTES を 0.2.0 にした。KI-10 の古い zip はユーザーの判断待ち） |
| TD-16 | KI-08（Windows 実機の検証）をしたら、TEST_REPORT 4章の BLOCKED（R-37 の T_N_E を含む）を結果に置き換える | KI-08 | ユーザー（実機が要る） | 一部済（2026-12-23。4章の BLOCKED は当時の記録として残し、結果は 11章 G に書いた） |
| TD-17 | KI-17: 資料「提供スペース画像の仕様」の見本の画像（利用者が渡した元の画像）を docs/ に置くか、リンクを外すか決める | KI-17 | ユーザー | 未 |
| TD-18 | PR #67 の修正（画面は1つだけ・stop_all で閉じる・setup.bat）を Windows 実機で確かめる | KI-08・KI-15 | ユーザー（実機が要る） | 一部済（2026-12-22。setup.bat・二重起動防止・stop_all.bat は実機で確認。main.bat で開いた画面との組み合わせはまだ） |
| TD-19 | 見守りモニター（monitor.bat・表示メニュー）を Windows 実機で、本物の抽出ロイド君の取得中・erume の毎日の配信中に開いて、進み具合・残り時間・エラーの吹き出しが合うか確かめる（Linux では release 20261213_2100 の抽出ロイド君を起動して待機・終わったを、erume の daily.mjs の実ログでエラーを確かめた） | KI-08 | ユーザー（実機が要る） | 未 |
| TD-20 | 中身を調べて代用する機能（core/autosub.py）を Windows 実機・本物の「名前の違うファイル」で確かめ、信用度の掛け率 auto_keep（0.9、未計測）を measure_confidence で測る | — | ユーザー（実機・実データが要る） | 未 |
| TD-21 | 3アプリを一緒に起動（[trio]）を Windows 実機で確かめる: start_all.bat・main.bat から3つ起動・抽出ロイド君の 起動.bat／start_all.bat や erume の 起動セットアップ.bat から起動して残りが起動・stop_all.bat で一緒に起動したものだけ止まる・erume の窓が最小化で開く（Linux では release 20261213_2100 の本物で確認済み） | TEST-TRIO | ユーザー（実機が要る） | 一部済（2026-12-15・12-22〜23。仲良し君からの起動・停止・二重起動防止は実機で確認＝TEST_REPORT W-10。ほかのアプリの BAT から始める場合はまだ） |
| TD-22 | GitHub の CI がアカウントの支払い・使用上限の問題で始まらない（2026-12-15 の main 64b5389 から）。直したら main と、手元のテストだけでマージした PR（#85 ほか）の分を CI で流し直し、TEST_REPORT に結果を足す | D-29 | ユーザー（GitHub の Billing & plans） | **やめた**（2026-12-20）: 利用者が支払いも無料枠も使わないと決め、test ワークフローを Actions の設定で無効にした（D-29）。CI で流し直す代わりに、手元のテストだけでマージした #80〜#85 を含む main `572676a` を手元で全テストした（TEST_REPORT TEST-CI-OFF） |
| TD-23 | 配布 zip の名前の決まりを1つにする（今は `<アプリ>_latest_<YYYYMMDD>[_<HHMM>].zip`、RELEASE_CHECKLIST は版入りの `nakayoshikun_<版>_<YYYYMMDD>.zip`）。古い latest の扱い（KI-10）と一緒に決める | GENERATED_FILES.md 6章・KI-10 | ユーザー | 未 |
| TD-24 | KI-23（テストがリポジトリの data/history/layouts.json を書く）を直す | KI-23 | 開発 | 済（2026-12-23・PR #96） |
| TD-25 | ストップ高・安の予想の検証（[ストップ高安の検証_2026-12.md](ストップ高安の検証_2026-12.md)）の採用候補（夜間PTS 95%以上・前日引け後の開示の有無）を 12/05 以降の予想記録と日報で、条件を変えずに確かめる。確かめてから strategies の条件や信頼度を変えるか決める。あわせて抽出ロイド君の tdnet を全銘柄・全営業日でためて見逃し率を出す | 検証 2026-12-18・12-20 | 開発（記録と日報が要る） | 一部（2026-12-23: 12/16〜12/22 の相場で、全銘柄に当てて確かめた。予想記録が無いので選んだ銘柄の的中は未。資料5章。第3回（PR #94 の分、10/08〜11/10 の全銘柄）も4章に取り込んだ） |
| TD-26 | PR #96 の修正（壊れた入力があっても続ける・画面のバックテスト・伏せ字）を Windows 実機に入れて、いつもの朝と夜の流れが変わらないことを確かめる | TEST_REPORT 11章 | ユーザー（実機が要る） | 未 |
| TD-27 | 利用者の PC のデータベースの 12/08 の分が setup.bat の合成データに替わっているか確かめ、替わっていれば控えを取ってから `store import --from 2026-12-08 --to 2026-12-08` で入れ直す | KI-38 | ユーザー（実機が要る） | 未 |
| TD-28 | Windows 実機で残ったものを片づける: 朝の取り込みが 6:30 までに終わるか（KI-39。直しは入れた）・スクロールバーのテストの切り分け（KI-42）・起動直後の停止の数え違い（KI-43）・PR #96 を入れた全テスト | KI-39・KI-42・KI-43 | 開発・ユーザー（実機が要る） | 未 |
| TD-29 | 「受け取り方」を「自動」にして5営業日、ファイルから集めたときと名前・中身・予想が同じかを見てから、既定を自動にするかを決める | KI-46 | ユーザー（実機が要る） | 未 |
| TD-30 | 統合自動運転を Windows 実機で確かめる。順番: ①`autopilot.bat --dry-run` で5営業日（配信はしない）→ ②`[deliver] mode = "dryrun"` → ③`"draft"` → ④テスト用のタグ → ⑤`"approve"`（erume の画面で承認）。それぞれユーザーの承認を得てから次へ進む。①の間に、朝と夕方の erume の予約・仲良し君の予約（6:00・19:00）と重なったときの様子も見る | TEST-AUTOPILOT | ユーザー（実機が要る） | 未 |
