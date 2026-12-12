@echo off
chcp 65001 >nul
rem ============================================================================
rem  仲良し君 一括起動（Windows）。ダブルクリックすると、確認 → 自動読み込み → メイン画面 の順に起動する。
rem    - このファイルの場所を基準に動く（どこから開いてもよい）
rem    - .venv（setup.bat が作る）の Python で動かす。無ければ setup.bat を案内して止まる
rem    - もう動いているものは起動しない（二重起動しない）
rem    - 起動・失敗の記録は logs\launcher.log（落ちた理由は logs\watch.out.log・logs\gui.out.log）
rem    - 1つだけ起動: start_all.bat --only watch（自動読み込みだけ）／ --only gui（メイン画面だけ）
rem  中身は python -m stoppred.tools.launcher start。
rem  このファイルは UTF-8・CRLF。1行目は ASCII のままにする（2行目の chcp 65001 から後を UTF-8 で読ませるため）。
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title 仲良し君 一括起動
if not exist "logs" mkdir "logs"
set PYTHONUTF8=1
set "VPY=%CD%\.venv\Scripts\python.exe"
echo.
echo  ==============================================
echo    仲良し君 一括起動
echo  ==============================================
if exist "%VPY%" goto run
echo %date% %time% start_all.bat: .venv が無いので起動しなかった>> "logs\launcher.log"
echo.
echo  [x] まだ初期設定がされていません（.venv がありません）。
echo      → 対処: 先に setup.bat をダブルクリックしてください（初回だけ）。
echo.
pause
exit /b 1

:run
"%VPY%" -m stoppred.tools.launcher start %*
set RC=%ERRORLEVEL%
echo.
if "%RC%"=="0" goto ok
echo  [x] 起動できなかったものがあります。上の [x]・✗ の行と「→ 対処」を見てください。
echo      記録: logs\launcher.log
echo.
pause
exit /b %RC%

:ok
echo  起動しました。このウィンドウは 5 秒後に閉じます（メイン画面・自動読み込みは動いたまま）。
echo  止めるときは stop_all.bat、様子を見るときは health_check.bat をダブルクリック。
timeout /t 5 >nul
exit /b 0
