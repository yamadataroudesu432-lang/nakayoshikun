@echo off
chcp 65001 >nul
rem ============================================================================
rem  仲良し君 一括終了（Windows）。start_all.bat で起動したもの（と、ログオン時に起動した自動読み込み）を安全に止める。
rem    - 止めるのは仲良し君のプロセスだけ（起動したときの記録・PID と作られた時刻で確かめる）。ポート番号や名前だけでは止めない
rem    - まず「閉じて」と頼み（各自が1秒以内に自分で閉じる）、15秒答えなければそのプロセスと子だけを止める
rem    - 止めたあと、残っていないかを確かめる。記録は logs\launcher.log
rem    - 1つだけ止める: stop_all.bat --only watch ／ --only gui
rem    - [trio] stop_together = true（既定）なら、start_all.bat などで一緒に起動した抽出ロイド君・erume も止める
rem      （自分で起動したものは止めない。抽出ロイド君は相手の stop を使い、取得中なら止めない）。仲良し君だけ: --no-trio
rem  注意: ログオン時のタスク「仲良し君 自動読み込み」は消さない（次にログオンするとまた動く）。
rem        ずっと止めたいなら config\watch.toml の enabled = false にして setup.bat をもう一度。
rem  このファイルは UTF-8・CRLF。1行目は ASCII のままにする。
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title 仲良し君 一括終了
if not exist "logs" mkdir "logs"
set PYTHONUTF8=1
set "VPY=%CD%\.venv\Scripts\python.exe"
echo.
echo  ==============================================
echo    仲良し君 一括終了
echo  ==============================================
if exist "%VPY%" goto run
echo  [x] .venv がありません（setup.bat をまだ流していない）。仲良し君は start_all.bat からは起動していません。
echo.
pause
exit /b 1

:run
"%VPY%" -m stoppred.tools.launcher stop %*
set RC=%ERRORLEVEL%
echo.
if "%RC%"=="0" goto ok
echo  [x] 止められなかったものがあります。上の ✗ の行と「→ 対処」を見てください。記録: logs\launcher.log
echo.
pause
exit /b %RC%

:ok
echo  止めました。このウィンドウは 5 秒後に閉じます。
timeout /t 5 >nul
exit /b 0
