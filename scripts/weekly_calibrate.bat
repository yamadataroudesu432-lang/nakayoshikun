@echo off
chcp 65001 >nul
rem 週1回の較正（Windows のタスク スケジューラから土曜 9:00 に呼ぶ。setup.bat が登録する）。
rem 到達率表の更新案（out\calibrate_*.toml）と比較表を出すだけで、設定は書き換えない。
rem このファイルは UTF-8・CRLF（daily_predict.bat と同じ。chcp 65001 と PYTHONUTF8=1 で文字化けを防ぐ）。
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
