@echo off
if defined NAKAYOSHI_UTF8 goto begin
set "NAKAYOSHI_UTF8=1"
chcp 65001 >nul
"%COMSPEC%" /d /c ""%~f0" %*"
set "NAKAYOSHI_RC=%ERRORLEVEL%"
set "NAKAYOSHI_UTF8=" & set "NAKAYOSHI_RC=" & exit /b %NAKAYOSHI_RC%
rem ============================================================================
rem  仲良し君 メイン画面（Windows）。このファイルをダブルクリックすると操作画面が開く。
rem    予想・答え合わせ・較正・休場日カレンダー・セットアップをボタンで流し、
rem    入力データ（_READY）・予想（_DONE）・答え合わせ（_JUDGED）・ログ・予想の20銘柄を目で見て確かめられる。
rem  先に setup.bat を1回ダブルクリックしておく（.venv を作る）。
rem  中身は python -m stoppred gui（Python 標準の tkinter。追加のインストールは要らない）。
rem  開けないときの原因は out\gui_error.log に残る。
rem  このファイルは UTF-8・CRLF。1行目は ASCII のままにする（2行目の chcp 65001 から後を UTF-8 で読ませるため）。
rem  1〜6行目: ふつうの日本語の Windows はコード ページ 932 で始まる。途中で chcp 65001 に切り替えると、cmd がこの先の日本語の行を読み違えて「コマンドとして認識されていません」を出す（2026-12-15 実機）。そこで 65001 にしてから、このファイルを新しい cmd で最初から読み直させる。
rem ============================================================================
:begin
set "NAKAYOSHI_UTF8="
setlocal EnableExtensions
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" goto nosetup
".venv\Scripts\python.exe" -c "import tkinter, stoppred.gui.app" >nul 2>&1
if errorlevel 1 goto noimport
rem 黒い画面を残さないよう pythonw.exe（画面なしの Python）で開く。無ければ python.exe で開く
if not exist ".venv\Scripts\pythonw.exe" goto console
start "" ".venv\Scripts\pythonw.exe" -m stoppred gui %*
exit /b 0

:console
".venv\Scripts\python.exe" -m stoppred gui %*
exit /b %ERRORLEVEL%

:nosetup
echo.
echo  まだ初期設定がされていません。先に setup.bat をダブルクリックしてください。
echo.
pause
exit /b 1

:noimport
echo.
echo  メイン画面を開けませんでした。原因:
".venv\Scripts\python.exe" -c "import tkinter, stoppred.gui.app"
echo.
echo  「No module named 'tkinter'」なら、Python に画面の部品（tcl/tk）が入っていません。
echo  https://www.python.org/downloads/ の Python 3.12 を入れ直し（「tcl/tk and IDLE」にチェック）、
echo  このフォルダの .venv を消してから setup.bat をもう一度ダブルクリックしてください。
echo  それ以外なら、setup.bat をもう一度ダブルクリックしてください。
echo.
pause
exit /b 1
