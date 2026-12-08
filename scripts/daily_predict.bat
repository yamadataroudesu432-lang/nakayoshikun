@echo off
rem 毎朝の予想（Windows のタスク スケジューラから平日 6:00 に呼ぶ）。引数で日付を渡すこともできる。
rem _READY が来るまで最大 30 分待つ（WAIT_MIN で変えられる）。終了コードは stoppred のもの。
setlocal
cd /d "%~dp0.."
if "%PYTHON%"=="" set PYTHON=python
if "%WAIT_MIN%"=="" set WAIT_MIN=30
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
set /a W=0
:wait
if exist "data\raw\%D%\_READY" goto run
if %W% GEQ %WAIT_MIN% goto run
timeout /t 60 /nobreak >nul
set /a W+=1
goto wait
:run
echo [%date% %time%] predict %D% 開始（_READY 待ち %W% 分）>> out\daily.log
%PYTHON% -m stoppred predict --date %D% >> out\daily.log 2>&1
set CODE=%ERRORLEVEL%
echo [%date% %time%] predict %D% 終了コード %CODE%>> out\daily.log
exit /b %CODE%
