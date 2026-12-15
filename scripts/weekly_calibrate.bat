@echo off
if defined NAKAYOSHI_UTF8 goto begin
set "NAKAYOSHI_UTF8=1"
chcp 65001 >nul
"%COMSPEC%" /d /c ""%~f0" %*"
set "NAKAYOSHI_RC=%ERRORLEVEL%"
set "NAKAYOSHI_UTF8=" & set "NAKAYOSHI_RC=" & exit /b %NAKAYOSHI_RC%
rem 週1回の較正（Windows のタスク スケジューラから土曜 9:00 に呼ぶ。setup.bat が登録する）。
rem 到達率表の更新案（out\calibrate_*.toml）と比較表を出すだけで、設定は書き換えない。
rem このファイルは UTF-8・CRLF（daily_predict.bat と同じ。chcp 65001 と PYTHONUTF8=1 で文字化けを防ぐ）。
rem  1〜6行目: ふつうの日本語の Windows はコード ページ 932 で始まる。途中で chcp 65001 に切り替えると、cmd がこの先の日本語の行を読み違えて「コマンドとして認識されていません」を出す（2026-12-15 実機）。そこで 65001 にしてから、このファイルを新しい cmd で最初から読み直させる。
:begin
set "NAKAYOSHI_UTF8="
setlocal
cd /d "%~dp0.."
set PYTHONUTF8=1
if "%PYTHON%"=="" if exist ".venv\Scripts\python.exe" set "PYTHON=%CD%\.venv\Scripts\python.exe"
if "%PYTHON%"=="" set PYTHON=python
if not exist out mkdir out
>> out\daily.log echo [%date% %time%] calibrate 開始
"%PYTHON%" -m stoppred calibrate >> out\daily.log 2>&1
set C=%ERRORLEVEL%
>> out\daily.log echo [%date% %time%] calibrate 終了コード %C%
exit /b %C%
