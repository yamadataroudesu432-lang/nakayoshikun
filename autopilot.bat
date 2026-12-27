@echo off
if defined NAKAYOSHI_UTF8 goto begin
set "NAKAYOSHI_UTF8=1"
chcp 65001 >nul
"%COMSPEC%" /d /c ""%~f0" %*"
set "NAKAYOSHI_RC=%ERRORLEVEL%"
set "NAKAYOSHI_UTF8=" & set "NAKAYOSHI_RC=" & exit /b %NAKAYOSHI_RC%
rem ============================================================================
rem  統合自動運転（Windows）。抽出ロイド君 → 肥し → 仲良し君 → erume を時間になったら順番に流す
rem    （python -m stoppred autopilot serve。設定は config\autopilot.toml。配信は既定で「しない」）。
rem  この窓を閉じるか Ctrl+C で終わる。autopilot.bat --dry-run なら、設定に関係なく配信だけしない。
rem  このファイルは UTF-8・CRLF。1行目は ASCII のままにする。1〜6行目の理由は health_check.bat と同じ。
rem ============================================================================
:begin
set "NAKAYOSHI_UTF8="
setlocal EnableExtensions
cd /d "%~dp0"
title 統合自動運転
if not exist "logs" mkdir "logs"
set PYTHONUTF8=1
set "VPY=%CD%\.venv\Scripts\python.exe"
echo.
echo  ==============================================
echo    統合自動運転
echo  ==============================================
if exist "%VPY%" goto run
echo  [x] 仮想環境 .venv がありません。
echo      → 対処: setup.bat をダブルクリック（初回だけ）。
where py >nul 2>&1 || where python >nul 2>&1 || echo  [x] Python も見つかりません。setup.bat が自動で入れます（winget が無ければ python.org から 3.12）。
echo.
pause
exit /b 1

:run
"%VPY%" -m stoppred autopilot serve %*
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
