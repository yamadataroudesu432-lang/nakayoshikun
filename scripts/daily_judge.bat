@echo off
if defined NAKAYOSHI_UTF8 goto begin
set "NAKAYOSHI_UTF8=1"
chcp 65001 >nul
"%COMSPEC%" /d /c ""%~f0" %*"
set "NAKAYOSHI_RC=%ERRORLEVEL%"
set "NAKAYOSHI_UTF8=" & set "NAKAYOSHI_RC=" & exit /b %NAKAYOSHI_RC%
rem 大引け後の答え合わせ（Windows のタスク スケジューラから平日 19:00 に呼ぶ。setup.bat が登録する）。予想が無いパターンは飛ばす。
rem このファイルは UTF-8・CRLF（daily_predict.bat と同じ。chcp 65001 と PYTHONUTF8=1 で文字化けを防ぐ）。
rem まず collect --for judge で、抽出ロイド君の「ストップ予想 大引け後」が取った当日の jpxquote・日報を足す。
rem 終わっていなければ最大 200 分（22:20 まで。erume の夜の配信が _JUDGED を 22:30 まで待つのに間に合う最後）待つ（JUDGE_WAIT_MIN）。
rem 手で置く運用は COLLECT=0。
rem  1〜6行目: ふつうの日本語の Windows はコード ページ 932 で始まる。途中で chcp 65001 に切り替えると、cmd がこの先の日本語の行を読み違えて「コマンドとして認識されていません」を出す（2026-12-15 実機）。そこで 65001 にしてから、このファイルを新しい cmd で最初から読み直させる。
:begin
set "NAKAYOSHI_UTF8="
setlocal
cd /d "%~dp0.."
set PYTHONUTF8=1
if "%PYTHON%"=="" if exist ".venv\Scripts\python.exe" set "PYTHON=%CD%\.venv\Scripts\python.exe"
if "%PYTHON%"=="" set PYTHON=python
set D=%1
if "%D%"=="" for /f %%i in ('powershell -NoProfile -Command "[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow,'Tokyo Standard Time').ToString('yyyy-MM-dd')"') do set D=%%i
if not exist out mkdir out
rem 統合運転の日（T_N_E\連携\運転の札.json が今日の日付で期限内）は、この予約を見送る。日付を渡して手で流したときは見送らない。
if not "%1"=="" goto noticket
"%PYTHON%" -m stoppred ticket >> out\daily.log 2>&1
if not %ERRORLEVEL% EQU 7 goto noticket
"%PYTHON%" -m stoppred backup --daily >> out\daily.log 2>&1
exit /b 0
:noticket
if "%JUDGE_WAIT_MIN%"=="" set JUDGE_WAIT_MIN=200
if "%COLLECT%"=="0" goto nocollect
>> out\daily.log echo [%date% %time%] collect --for judge %D% 開始
"%PYTHON%" -m stoppred collect --for judge --date %D% --wait-min %JUDGE_WAIT_MIN% >> out\daily.log 2>&1
>> out\daily.log echo [%date% %time%] collect --for judge %D% 終了コード %ERRORLEVEL%
:nocollect
rem パターンは STRATEGIES（空白区切り、既定 stop_next_day hold_1week long_term）。終了コードは一番大きいもの。
rem ログの echo は「>> ファイル」を先に書く（「コード 4>>」と書くと 4 が別の出力先の番号と読まれるため）。
if "%STRATEGIES%"=="" set STRATEGIES=stop_next_day hold_1week long_term
set CODE=0
for %%s in (%STRATEGIES%) do call :one %%s
rem 予想タイプの答え合わせ（決済日が来た分。日足はデータベースから読む）。TYPES=0 なら流さない
if "%TYPES%"=="0" goto notypes
"%PYTHON%" -m stoppred types judge >> out\daily.log 2>&1
>> out\daily.log echo [%date% %time%] types judge 終了コード %ERRORLEVEL%
:notypes
rem 記録と設定の控え（1日1回・10世代。config\control.toml の [backup]）。失敗しても終了コードには入れない
"%PYTHON%" -m stoppred backup --daily >> out\daily.log 2>&1
exit /b %CODE%

:one
>> out\daily.log echo [%date% %time%] judge %D% %1 開始
"%PYTHON%" -m stoppred judge --date %D% --strategy %1 --skip-missing >> out\daily.log 2>&1
set C=%ERRORLEVEL%
>> out\daily.log echo [%date% %time%] judge %D% %1 終了コード %C%
if %C% GTR %CODE% set CODE=%C%
goto :eof
