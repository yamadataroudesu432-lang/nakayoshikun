@echo off
rem 大引け後の答え合わせ（Windows のタスク スケジューラから平日 19:00 に呼ぶ）。予想が無いパターンは飛ばす。
rem 抽出roid君1号の jpxquote は大引け後に始めても 17時過ぎに終わるので、16:00 では早すぎる。
rem EXTRACTOR_OUTPUT に抽出roid君1号の output フォルダを入れておくと、先に collect --judge で当日の jpxquote を足す。
setlocal
cd /d "%~dp0.."
if "%PYTHON%"=="" set PYTHON=python
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
if not "%EXTRACTOR_OUTPUT%"=="" %PYTHON% -m stoppred collect --src "%EXTRACTOR_OUTPUT%" --date %D% --judge >> out\daily.log 2>&1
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
