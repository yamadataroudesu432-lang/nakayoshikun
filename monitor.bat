@echo off
if defined NAKAYOSHI_UTF8 goto begin
set "NAKAYOSHI_UTF8=1"
chcp 65001 >nul
"%COMSPEC%" /d /c ""%~f0" %*"
set "NAKAYOSHI_RC=%ERRORLEVEL%"
set "NAKAYOSHI_UTF8=" & set "NAKAYOSHI_RC=" & exit /b %NAKAYOSHI_RC%
rem ============================================================================
rem  仲良し君 3アプリの見守りモニター（Windows）。ダブルクリックで、抽出ロイド君・仲良し君・erume の自動実行を
rem  ロボットのアニメで見守る窓が開く（進み具合・残り時間・エラーの吹き出し・各アプリの今の設定）。
rem    monitor.bat --demo  … 模擬データ（デモ）で動かす（ほかのアプリが無くても全部の状態が順に出る。テスト用）
rem  メイン画面のメニュー「表示 → 3アプリの見守りモニター」からも開ける（どちらから開いても1つだけ）。
rem  相手のアプリは読むだけ（書き換えない）。設定は config\control.toml の [appmonitor]（窓の下の段で変えると残る）。
rem  中身は python -m stoppred appmonitor。このファイルは UTF-8・CRLF。1行目は ASCII のままにする。
rem  1〜6行目: ふつうの日本語の Windows はコード ページ 932 で始まる。途中で chcp 65001 に切り替えると、cmd がこの先の日本語の行を読み違えて「コマンドとして認識されていません」を出す（2026-12-15 実機）。そこで 65001 にしてから、このファイルを新しい cmd で最初から読み直させる。
rem ============================================================================
:begin
set "NAKAYOSHI_UTF8="
setlocal EnableExtensions
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" goto nosetup
".venv\Scripts\python.exe" -c "import tkinter, stoppred.gui.monitor_window" >nul 2>&1
if errorlevel 1 goto noimport
rem 黒い画面を残さないよう pythonw.exe で開く（もう開いていれば、そう知らせて終わる）。無ければ python.exe で開く
if not exist ".venv\Scripts\pythonw.exe" goto console
start "" ".venv\Scripts\pythonw.exe" -m stoppred appmonitor %*
exit /b 0

:console
".venv\Scripts\python.exe" -m stoppred appmonitor %*
if errorlevel 1 pause
exit /b %ERRORLEVEL%

:nosetup
echo.
echo  まだ初期設定がされていません。先に setup.bat をダブルクリックしてください。
echo.
pause
exit /b 1

:noimport
echo.
echo  見守りモニターを開けませんでした。原因:
".venv\Scripts\python.exe" -c "import tkinter, stoppred.gui.monitor_window"
echo.
echo  「No module named 'tkinter'」なら、Python に画面の部品（tcl/tk）が入っていません。
echo  https://www.python.org/downloads/ の Python 3.12 を入れ直し（「tcl/tk and IDLE」にチェック）、
echo  このフォルダの .venv を消してから setup.bat をもう一度ダブルクリックしてください。
echo  それ以外なら、setup.bat をもう一度ダブルクリックしてください。
echo.
pause
exit /b 1
