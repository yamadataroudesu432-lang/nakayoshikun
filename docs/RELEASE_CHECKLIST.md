# リリース前チェック（RELEASE_CHECKLIST）

配布 zip を作る前に、上から順に通す。結果（PASS / FAIL / NOT TESTED / BLOCKED）は [TEST_REPORT.md](TEST_REPORT.md) に書く。**試していない項目を PASS にしない。**

## 1. 中身

- [ ] main が配布したいコミットになっている（開いている PR を入れるか決めた）
- [ ] [VERSION](VERSION) を上げた（[PROJECT_RULES.md](PROJECT_RULES.md) の版の決まり）。`pyproject.toml` の version も合わせるか決めた
- [ ] [CHANGELOG.md](CHANGELOG.md) の「未リリース」を版の節に移した
- [ ] [RELEASE_NOTES.md](RELEASE_NOTES.md) に1節足した
- [ ] [FEATURES.md](FEATURES.md)・[KNOWN_ISSUES.md](KNOWN_ISSUES.md)・[PROJECT_STATUS.md](PROJECT_STATUS.md) が今の中身に合っている
- [ ] 秘密が入っていない（`*.local.toml`・URL・トークン。`git grep` で確かめる）
- [ ] predict.json の形を変えたなら schema_version を上げ、erume 側に伝えた
- [ ] 閾値を変えたなら rule_version を上げた

## 2. 自動テスト

- [ ] 手元で全テスト（Python 3.11・3.13）が通った（GitHub Actions は 2026-12-20 から止めてある。D-29）
- [ ] 画面のテストも流した（tkinter と画面のある環境。Linux なら xvfb）

## 3. Windows 実機（前回の記録は TEST_REPORT 11章 G＝2026-12-22〜23。KI-08）

- [ ] 新しいフォルダで `setup.bat`（Python が無い PC なら winget で入るか）
- [ ] 2回目の `setup.bat` で「入れ直しはしません」と出る
- [ ] タスク スケジューラに「仲良し君 予想／答え合わせ／較正／自動読み込み」が入る（`health_check.bat --full`）
- [ ] デスクトップに「仲良し君」ができ、ダブルクリックで画面が開く
- [ ] `start_all.bat` → 自動読み込みと画面が起動、ウィンドウが5秒で閉じる
- [ ] もう一度 `start_all.bat` → 二重に起動しない
- [ ] `stop_all.bat` → 両方止まり、タスク マネージャーに python / pythonw が残らない
- [ ] `start_all.bat` で再起動できる
- [ ] `.venv` を一時的に名前を変えて `start_all.bat` → 原因と対処が出て画面が閉じない（確かめたら名前を戻す）
- [ ] main.bat・デスクトップの「仲良し君」で開いた画面がある状態で start_all.bat を流して2つ目が開かないこと、stop_all.bat で閉じることを確かめた（KI-15 の修正を Windows で確かめる）
- [ ] メイン画面で「朝の処理をまとめて」「夜の処理をまとめて」が流れる（抽出ロイド君のデータか手置きのデータで）
- [ ] 予想 → `_DONE` → erume が読む（erume を使う場合）
- [ ] 画像を書き出す・Excel で開く・予想データのダウンロード
- [ ] 表示倍率 ＋／− で文字と表の行が大きくなる
- [ ] 「設定 → 保存先（T_N_E）」の「セット」でデスクトップ（OneDrive に移したデスクトップでも）に T_N_E ができ、2回目は何も変えない
- [ ] 予想・画像を書いたあと `T_N_E\仲良し君out\提供画像\予想画像\<予想日>.png` ができ、erume がそれを読む（erume を使う場合）
- [ ] 抽出ロイド君の data・output の日付フォルダから「① 予想用のデータを取り込む」で読める・予想の前の前日/当日確認が出る
- [ ] F9・右の縦のボタンで「実行中ログ」に切り替わり、`logs\実行中ログ.log` に日本語で残る

## 4. 配布物

- [ ] zip の中身が Git のファイルと一致（data/・out/・logs/・.venv/・*.local.toml が入っていない）
- [ ] .bat が CRLF のまま入っている
- [ ] 名前に日付と版を入れた（例 `nakayoshikun_0.2.0_YYYYMMDD.zip`）。古い zip の扱いを決めた（KI-10）
