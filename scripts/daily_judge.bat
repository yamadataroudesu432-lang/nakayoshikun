@echo off
rem 大引け後の答え合わせ（Windows のタスク スケジューラから平日 16:00 に呼ぶ）。
setlocal
cd /d "%~dp0.."
if "%PYTHON%"=="" set PYTHON=python
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
echo [%date% %time%] judge %D% 開始>> out\daily.log
%PYTHON% -m stoppred judge --date %D% >> out\daily.log 2>&1
set CODE=%ERRORLEVEL%
echo [%date% %time%] judge %D% 終了コード %CODE%>> out\daily.log
exit /b %CODE%
