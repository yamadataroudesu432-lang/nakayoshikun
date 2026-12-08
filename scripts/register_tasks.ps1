# タスクスケジューラに stoppred の毎日の実行を登録する（Windows）。設計書 10章。
# 使い方（PowerShell をこのリポジトリのフォルダで開いて）:
#   powershell -ExecutionPolicy Bypass -File scripts\register_tasks.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\register_tasks.ps1 -PredictTime 06:10 -JudgeTime 23:00
#   powershell -ExecutionPolicy Bypass -File scripts\register_tasks.ps1 -Remove     # 登録を消す
param(
    [string]$PredictTime = "06:00",
    [string]$JudgeTime = "22:30",
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Tasks = @(
    @{ Name = "stoppred_predict"; Bat = "scripts\run_predict.bat"; Time = $PredictTime; Desc = "ストップ高安予想（_READY を待って predict）" },
    @{ Name = "stoppred_judge";   Bat = "scripts\run_judge.bat";   Time = $JudgeTime;   Desc = "ストップ高安予想の答え合わせ（judge）" }
)
foreach ($t in $Tasks) {
    if (Get-ScheduledTask -TaskName $t.Name -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $t.Name -Confirm:$false
        Write-Host "消しました: $($t.Name)"
    }
    if ($Remove) { continue }
    $action = New-ScheduledTaskAction -Execute (Join-Path $Root $t.Bat) -WorkingDirectory $Root
    # 平日だけ。祝日・年末年始は run_daily.py が config\holidays.csv を見て何もせず終わる
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $t.Time
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $t.Name -Description $t.Desc -Action $action -Trigger $trigger `
        -Settings $settings | Out-Null
    Write-Host "登録しました: $($t.Name)  平日 $($t.Time)  → $($t.Bat)"
}
if (-not $Remove) {
    Write-Host ""
    Write-Host "確認: タスクスケジューラ（taskschd.msc）の「タスク スケジューラ ライブラリ」に stoppred_predict と stoppred_judge があること。"
    Write-Host "試しに今すぐ動かす: Start-ScheduledTask -TaskName stoppred_predict"
}
