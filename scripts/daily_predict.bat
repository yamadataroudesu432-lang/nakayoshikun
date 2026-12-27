@echo off
if defined NAKAYOSHI_UTF8 goto begin
set "NAKAYOSHI_UTF8=1"
chcp 65001 >nul
"%COMSPEC%" /d /c ""%~f0" %*"
set "NAKAYOSHI_RC=%ERRORLEVEL%"
set "NAKAYOSHI_UTF8=" & set "NAKAYOSHI_RC=" & exit /b %NAKAYOSHI_RC%
rem 毎朝の予想（Windows のタスク スケジューラから平日 6:00 に呼ぶ。setup.bat が登録する）。引数で日付を渡すこともできる。
rem このファイルは UTF-8・CRLF。2行目の chcp 65001 で日本語を UTF-8 として読ませ、PYTHONUTF8=1 で
rem Python の出力も UTF-8 にそろえる（out\daily.log が文字化けしないように）。
rem まず collect で抽出ロイド君の取得記録（output\manifest\）から data\raw\<今日>\ を作る。
rem 「ストップ予想 予想直前」が終わっていなければ最大 30 分待つ（WAIT_MIN で変えられる。取らせる・集め直す時間も合わせた合計）。
rem 手でファイルを置く運用は COLLECT=0（collect を飛ばして、ファイルを書き終わるのを待つ）。終了コードは stoppred のもの。
rem ALLOW_MISSING=1 なら、必須データが足りなくても代用して予想する（predict --allow-missing。信用度が下がる）。
rem  1〜6行目: ふつうの日本語の Windows はコード ページ 932 で始まる。途中で chcp 65001 に切り替えると、cmd がこの先の日本語の行を読み違えて「コマンドとして認識されていません」を出す（2026-12-15 実機）。そこで 65001 にしてから、このファイルを新しい cmd で最初から読み直させる。
:begin
set "NAKAYOSHI_UTF8="
setlocal
cd /d "%~dp0.."
set PYTHONUTF8=1
rem Python は setup.bat が作った .venv を優先する（環境変数 PYTHON で変えられる）
if "%PYTHON%"=="" if exist ".venv\Scripts\python.exe" set "PYTHON=%CD%\.venv\Scripts\python.exe"
if "%PYTHON%"=="" set PYTHON=python
if "%WAIT_MIN%"=="" set WAIT_MIN=30
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
rem 統合運転の日（T_N_E\連携\運転の札.json が今日の日付で期限内）は、この予約を見送る。日付を渡して手で流したときは見送らない。
if not "%1"=="" goto noticket
"%PYTHON%" -m stoppred ticket >> out\daily.log 2>&1
if %ERRORLEVEL% EQU 7 exit /b 0
:noticket
rem 休場日カレンダーに今年・来年が無ければ足す（年が変わったとき用。入っていれば何もしない）
"%PYTHON%" -m stoppred calendar --quiet >> out\daily.log 2>&1
set T0=0
set T1=0
if "%COLLECT%"=="0" goto nocollect
for /f %%i in ('powershell -NoProfile -Command "[Math]::Floor(([DateTime]::UtcNow-[DateTime]'2020-01-01').TotalMinutes)"') do set T0=%%i
>> out\daily.log echo [%date% %time%] collect %D% 開始
"%PYTHON%" -m stoppred collect --date %D% --wait-min %WAIT_MIN% >> out\daily.log 2>&1
>> out\daily.log echo [%date% %time%] collect %D% 終了コード %ERRORLEVEL%
rem collect が待った分は、この下の待ちから引く（合わせて WAIT_MIN 分まで。KI-39）
for /f %%i in ('powershell -NoProfile -Command "[Math]::Floor(([DateTime]::UtcNow-[DateTime]'2020-01-01').TotalMinutes)"') do set T1=%%i
:nocollect
set /a W=T1-T0
:wait
rem collect が集め終わったか、手で置いたファイルを書き終わって必須がそろっていれば進む（どの書き方の日付フォルダでも）
"%PYTHON%" -m stoppred readiness --date %D% --start-ok >nul 2>&1
if not errorlevel 1 goto run
if %W% GEQ %WAIT_MIN% goto run
rem timeout はタスク スケジューラ（画面なし）だと待たずに失敗するので ping で60秒待つ
ping -n 61 127.0.0.1 >nul
set /a W+=1
goto wait
:run
rem パターンは STRATEGIES（空白区切り、既定 stop_next_day hold_1week long_term）。終了コードは一番大きいもの。
rem ログの echo は「>> ファイル」を先に書く（「コード 4>>」と書くと 4 が別の出力先の番号と読まれるため）。
if "%STRATEGIES%"=="" set STRATEGIES=stop_next_day hold_1week long_term
set AM=
if "%ALLOW_MISSING%"=="1" set AM=--allow-missing
set CODE=0
for %%s in (%STRATEGIES%) do call :one %%s
rem 予想タイプ（一覧の全タイプ。config\predict_types.toml）を全部流して残す。TYPES=0 なら流さない。終了コードには入れない
if "%TYPES%"=="0" goto notypes
>> out\daily.log echo [%date% %time%] types run %D% 開始
"%PYTHON%" -m stoppred types run --date %D% >> out\daily.log 2>&1
>> out\daily.log echo [%date% %time%] types run %D% 終了コード %ERRORLEVEL%
:notypes
exit /b %CODE%

:one
>> out\daily.log echo [%date% %time%] predict %D% %1 開始（データ待ち %W% 分）
"%PYTHON%" -m stoppred predict --date %D% --strategy %1 %AM% >> out\daily.log 2>&1
set C=%ERRORLEVEL%
>> out\daily.log echo [%date% %time%] predict %D% %1 終了コード %C%
if %C% GTR %CODE% set CODE=%C%
goto :eof
