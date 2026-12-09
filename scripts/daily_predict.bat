@echo off
rem 毎朝の予想（Windows のタスク スケジューラから平日 6:00 に呼ぶ）。引数で日付を渡すこともできる。
rem まず collect で抽出ロイド君の取得記録（output\manifest\）から data\raw\<今日>\ を作って _READY を置く。
rem 「ストップ予想 予想直前」が終わっていなければ最大 30 分待つ（WAIT_MIN で変えられる）。
rem 手でファイルを置く運用は COLLECT=0（collect を飛ばして _READY だけ待つ）。終了コードは stoppred のもの。
setlocal
cd /d "%~dp0.."
if "%PYTHON%"=="" set PYTHON=python
if "%WAIT_MIN%"=="" set WAIT_MIN=30
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
if "%COLLECT%"=="0" goto nocollect
>> out\daily.log echo [%date% %time%] collect %D% 開始
%PYTHON% -m stoppred collect --date %D% --wait-min %WAIT_MIN% >> out\daily.log 2>&1
>> out\daily.log echo [%date% %time%] collect %D% 終了コード %ERRORLEVEL%
:nocollect
set /a W=0
:wait
if exist "data\raw\%D%\_READY" goto run
if %W% GEQ %WAIT_MIN% goto run
timeout /t 60 /nobreak >nul
set /a W+=1
goto wait
:run
rem パターンは STRATEGIES（空白区切り、既定 stop_next_day hold_1week）。終了コードは一番大きいもの。
rem ログの echo は「>> ファイル」を先に書く（「コード 4>>」と書くと 4 が別の出力先の番号と読まれるため）。
if "%STRATEGIES%"=="" set STRATEGIES=stop_next_day hold_1week
set CODE=0
for %%s in (%STRATEGIES%) do call :one %%s
exit /b %CODE%

:one
>> out\daily.log echo [%date% %time%] predict %D% %1 開始（_READY 待ち %W% 分）
%PYTHON% -m stoppred predict --date %D% --strategy %1 >> out\daily.log 2>&1
set C=%ERRORLEVEL%
>> out\daily.log echo [%date% %time%] predict %D% %1 終了コード %C%
if %C% GTR %CODE% set CODE=%C%
goto :eof
