@echo off
if defined NAKAYOSHI_UTF8 goto begin
set "NAKAYOSHI_UTF8=1"
chcp 65001 >nul
"%COMSPEC%" /d /c ""%~f0" %*"
set "NAKAYOSHI_RC=%ERRORLEVEL%"
set "NAKAYOSHI_UTF8=" & set "NAKAYOSHI_RC=" & exit /b %NAKAYOSHI_RC%
rem ============================================================================
rem  仲良し君 一括セットアップ（Windows）。このファイルをダブルクリックするだけで初期設定が全部終わる。
rem    1. Python 3.11 以上を探す（無ければ winget で Python 3.12 を入れる）
rem    2. .venv（このフォルダ専用の Python 環境）を作り、足りないときだけ pandas・openpyxl・xlrd・Pillow・pytest を入れる
rem    3. python -m stoppred setup を流す（フォルダ・休場日カレンダー・抽出ロイド君の場所・
rem       タスク スケジューラへの毎日の自動実行の登録・動作確認・デスクトップに「仲良し君」のショートカット）
rem    4. 最後にメイン画面（main.bat と同じ画面）を開く
rem  抽出ロイド君のフォルダをこのファイルの上にドラッグ＆ドロップすると、その場所を使う。
rem  何度実行してもよい（足りない分だけ足し、タスクは登録し直す）。入っているライブラリはアップグレードしない。
rem  次からは start_all.bat（一括起動）・stop_all.bat（一括終了）・health_check.bat（稼働チェック）。時刻は config\setup.toml。
rem  このファイルは UTF-8・CRLF。1行目は ASCII のままにする（2行目の chcp 65001 から後を UTF-8 で読ませるため）。
rem  1〜6行目: ふつうの日本語の Windows はコード ページ 932 で始まる。途中で chcp 65001 に切り替えると、cmd がこの先の日本語の行を読み違えて「コマンドとして認識されていません」を出す（2026-12-15 実機）。そこで 65001 にしてから、このファイルを新しい cmd で最初から読み直させる。
rem ============================================================================
:begin
set "NAKAYOSHI_UTF8="
setlocal EnableExtensions
cd /d "%~dp0"
title 仲良し君 一括セットアップ
echo.
echo  ==============================================
echo    仲良し君 一括セットアップ
echo  ==============================================
echo    終わるまでこのウィンドウを閉じないでください（初回は 3〜10 分）。
echo.

rem --- 1. Python 3.11 以上を探す ---------------------------------------------
set "PY="
call :trypy py -3.13
call :trypy py -3.12
call :trypy py -3.11
call :trypy py -3
call :trypy python
if not defined PY for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :trypy "%%~d\python.exe"
if defined PY goto havepy

echo  Python 3.11 以上が見つからないので、winget で Python 3.12 を入れます…
where winget >nul 2>&1
if errorlevel 1 goto nopython
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :trypy "%%~d\python.exe"
if defined PY goto havepy

:nopython
echo.
echo  [x] Python を自動で入れられませんでした。
echo      https://www.python.org/downloads/ から Python 3.12 を入れて
echo      （最初の画面の「Add python.exe to PATH」にチェック）、もう一度 setup.bat をダブルクリックしてください。
set RC=1
goto end

:havepy
echo  [ok] Python: %PY%

rem --- 2. .venv を作ってライブラリを入れる ------------------------------------
if exist ".venv\Scripts\python.exe" goto havevenv
echo  .venv（このフォルダ専用の Python 環境）を作っています…
%PY% -m venv .venv
if errorlevel 1 goto novenv
:havevenv
set "VPY=%CD%\.venv\Scripts\python.exe"
if not exist "logs" mkdir "logs"
rem 足りないときだけ入れる（入っている物を無条件にアップグレード・入れ直しはしない）
"%VPY%" -m stoppred.tools.launcher deps --quiet >nul 2>&1
if errorlevel 1 goto installdeps
"%VPY%" -c "import pytest" >nul 2>&1
if errorlevel 1 goto installdeps
echo  [ok] 必要なライブラリはそろっています（入れ直しはしません）
goto afterdeps
:installdeps
echo  足りないライブラリ（pandas・openpyxl・xlrd・Pillow・pytest のうち無い物）を入れています…
"%VPY%" -m pip install --disable-pip-version-check -q -e ".[dev]"
if errorlevel 1 goto nopip
echo  [ok] ライブラリを入れました
:afterdeps
rem ドラッグ＆ドロップの部品（任意）。無いときだけ入れる。入れられなくても続ける（クリックで選ぶ形で使える）
"%VPY%" -c "import tkinterdnd2" >nul 2>&1
if not errorlevel 1 goto afterdnd
echo  ドラッグ＆ドロップの部品（tkinterdnd2）を入れています…
"%VPY%" -m pip install --disable-pip-version-check -q "tkinterdnd2>=0.4"
if errorlevel 1 echo  [!] tkinterdnd2 を入れられませんでした（ネット接続を確かめる）。メイン画面の左下はクリックで選ぶ形で使えます
if not errorlevel 1 echo  [ok] tkinterdnd2 を入れました
:afterdnd

rem --- 3. 残りの初期設定（Python 側） -----------------------------------------
set PYTHONUTF8=1
if "%~1"=="" goto noarg
if exist "%~1\" goto dirarg
"%VPY%" -m stoppred setup %*
goto aftersetup
:dirarg
"%VPY%" -m stoppred setup --extractor-out "%~1"
goto aftersetup
:noarg
"%VPY%" -m stoppred setup
:aftersetup
set RC=%ERRORLEVEL%
goto end

:novenv
echo  [x] .venv を作れませんでした。上のエラーを見てください。
set RC=1
goto end

:nopip
echo  [x] ライブラリを入れられませんでした。インターネットにつながっているか確かめて、もう一度実行してください。
set RC=1
goto end

:end
if exist "%CD%\.venv\Scripts\python.exe" "%CD%\.venv\Scripts\python.exe" -m stoppred.tools.launcher note setup.bat 終了コード %RC% >nul 2>&1
echo.
if "%RC%"=="0" echo  終わりました。結果は out\setup.log にも残っています。
if not "%RC%"=="0" echo  うまくいかなかった項目があります（上の [x] や ✗ の行）。結果は out\setup.log にも残っています。
if not exist ".venv\Scripts\pythonw.exe" goto endpause
echo.
echo  メイン画面が別のウィンドウで開きます（開かなければ main.bat をダブルクリック）。
echo  このウィンドウは閉じてかまいません。メイン画面は開いたままです。
echo  次からはデスクトップの「仲良し君」か、このフォルダの main.bat をダブルクリックしてください。
:endpause
echo.
pause
exit /b %RC%

rem --- Python 3.11 以上なら PY に入れる -----------------------------------------
:trypy
if defined PY goto :eof
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=%*"
goto :eof
