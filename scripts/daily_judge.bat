@echo off
rem 大引け後の答え合わせ（Windows のタスク スケジューラから平日 16:00 に呼ぶ）。予想が無いパターンは飛ばす。
setlocal
cd /d "%~dp0.."
if "%PYTHON%"=="" set PYTHON=python
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
rem パターンは STRATEGIES（空白区切り、既定 stop_next_day hold_1week）。終了コードは一番大きいもの。
rem ログの echo は「>> ファイル」を先に書く（「コード 4>>」と書くと 4 が別の出力先の番号と読まれるため）。
if "%STRATEGIES%"=="" set STRATEGIES=stop_next_day hold_1week
set CODE=0
for %%s in (%STRATEGIES%) do call :one %%s
exit /b %CODE%

:one
>> out\daily.log echo [%date% %time%] judge %D% %1 開始
%PYTHON% -m stoppred judge --date %D% --strategy %1 --skip-missing >> out\daily.log 2>&1
set C=%ERRORLEVEL%
>> out\daily.log echo [%date% %time%] judge %D% %1 終了コード %C%
if %C% GTR %CODE% set CODE=%C%
goto :eof
