@echo off
rem 毎朝の予想（Windows のタスク スケジューラから平日 6:00 に呼ぶ）。引数で日付を渡すこともできる。
rem _READY が来るまで最大 30 分待つ（WAIT_MIN で変えられる）。終了コードは stoppred のもの。
rem EXTRACTOR_OUTPUT に抽出roid君1号の output フォルダを入れておくと、待つ間 1分ごとに collect で
rem 前営業日の大引け後と今朝の取得を data\raw\<今日>\ に集め、必須がそろったら _READY を置く。
setlocal
cd /d "%~dp0.."
if "%PYTHON%"=="" set PYTHON=python
if "%WAIT_MIN%"=="" set WAIT_MIN=30
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
set /a W=0
:wait
if not "%EXTRACTOR_OUTPUT%"=="" %PYTHON% -m stoppred collect --src "%EXTRACTOR_OUTPUT%" --date %D% >> out\daily.log 2>&1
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
