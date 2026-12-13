@echo off
chcp 65001 >nul
rem ============================================================================
rem  仲良し君 稼働チェック（Windows）。何も起動・終了しない。調べて結果を出すだけ
rem    （足りない out・logs・data/raw のフォルダだけは作る。中身には触らない）。
rem    Python・.venv・ライブラリ・tkinter・フォルダ・設定ファイルの書き方・自動読み込み／メイン画面が動いているか・
rem    自動読み込みが固まっていないか・ローカルAI（設定でオンのときだけ）につながるか
rem    もっと詳しく（毎日の自動実行の登録・入力・出力まで）: health_check.bat --full（python -m stoppred doctor も流す）
rem  記録は logs\launcher.log。
rem  このファイルは UTF-8・CRLF。1行目は ASCII のままにする。
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title 仲良し君 稼働チェック
if not exist "logs" mkdir "logs"
set PYTHONUTF8=1
set "VPY=%CD%\.venv\Scripts\python.exe"
echo.
echo  ==============================================
echo    仲良し君 稼働チェック
echo  ==============================================
if exist "%VPY%" goto run
echo  [x] 仮想環境 .venv がありません。
echo      → 対処: setup.bat をダブルクリック（初回だけ）。
where py >nul 2>&1 || where python >nul 2>&1 || echo  [x] Python も見つかりません。setup.bat が自動で入れます（winget が無ければ python.org から 3.12）。
echo.
pause
exit /b 1

:run
"%VPY%" -m stoppred.tools.launcher health %*
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
