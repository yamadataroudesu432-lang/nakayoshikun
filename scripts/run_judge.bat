@echo off
rem 大引け後の答え合わせ（タスクスケジューラから呼ぶ）。設計書 10章。docs\自動実行の手順.md を参照。
rem PYTHON はこのフォルダの .venv を優先し、無ければ py -3 を使う。
setlocal
cd /d "%~dp0.."
set PYTHONUTF8=1
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=py -3")
%PY% scripts\run_daily.py judge %*
exit /b %ERRORLEVEL%
