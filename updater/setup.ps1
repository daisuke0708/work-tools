<#
.SYNOPSIS
  work-tools 自動更新 初回セットアップ（セットアップする人が1回だけ実行）
.DESCRIPTION
  1. Git の有無を確認（無ければ winget での導入をその場で確認してから行う）
  2. リポジトリを初回取得（GitHub ログインはこのとき1回だけ）
  3. 1回更新を実行して動作確認
  4. タスクスケジューラへ自動更新を登録
     - ログオン時（2分後）
     - 毎日 8:00
     - 1時間ごと（毎時。更新が来たら1時間以内に反映するため）
     どちらも画面を出さずに実行し、結果はログファイルに残します。
     管理者権限は不要です（現在のユーザーのタスクとして登録）。
  作業者は以降、何もしなくて大丈夫です。
.PARAMETER Remove
  登録した自動更新タスクを解除します。
#>
param([switch]$Remove)

$ErrorActionPreference = 'Stop'
$TaskLogon = 'work-tools自動更新（ログオン時）'
$TaskDaily = 'work-tools自動更新（毎日）'

if ($Remove) {
    foreach ($name in @($TaskLogon, $TaskDaily)) {
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
            Write-Host "解除しました: $name"
        } else {
            Write-Host "登録されていません: $name"
        }
    }
    exit 0
}

Write-Host '=== work-tools 自動更新 セットアップ ==='
Write-Host 'この作業は初回に1回だけです。以降、作業者は何もしなくて大丈夫です。'
Write-Host ''

# ---- 1. Git の確認 ----
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host 'Git が入っていません。'
    $answer = Read-Host 'winget で Git を導入しますか？ (Y/N)'
    if ($answer -match '^[Yy]') {
        winget install --id Git.Git -e --source winget
        # 導入直後はパスが通っていないことがあるので読み直す
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                    [Environment]::GetEnvironmentVariable('Path', 'User')
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
            Write-Host 'Git の導入後、このセットアップをもう一度実行してください。'
            exit 1
        }
    } else {
        Write-Host '次のコマンドで導入してから、もう一度実行してください。'
        Write-Host '  winget install --id Git.Git -e --source winget'
        exit 1
    }
}
Write-Host 'Git: OK'

# ---- 2. 初回取得＋動作確認（update-tools.ps1 をそのまま使う）----
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$updater = Join-Path $here 'update-tools.ps1'
if (-not (Test-Path $updater)) {
    Write-Host "update-tools.ps1 が見つかりません: $updater"
    exit 1
}
Write-Host ''
Write-Host 'リポジトリの取得と初回更新を行います。'
Write-Host 'GitHub のログイン画面が出たら、ブラウザでログインしてください（初回だけです）。'
Write-Host ''
& powershell -NoProfile -ExecutionPolicy Bypass -File $updater
if ($LASTEXITCODE -ne 0) {
    Write-Host ''
    Write-Host '初回更新でエラーが出ました。上の表示を確認してください。'
    Write-Host '直したら、このセットアップをもう一度実行してください。'
    exit 1
}

# ---- 3. 自動更新の登録 ----
# 以降はリポジトリ内の updater を使う（それ自体も自動で最新化される）
$repoUpdater = Join-Path $env:USERPROFILE 'work-tools\updater\update-tools.ps1'
if (-not (Test-Path $repoUpdater)) { $repoUpdater = $updater }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$repoUpdater`" -Quiet"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
    -MultipleInstances IgnoreNew

$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$triggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$triggerLogon.Delay = 'PT2M'
$registered = $true
try {
    Register-ScheduledTask -TaskName $TaskLogon -Action $action -Trigger $triggerLogon `
        -Settings $settings -Principal $principal -Description 'work-tools を GitHub から自動更新（ログオン時、画面なし）' -Force -ErrorAction Stop | Out-Null
    $triggerDaily = New-ScheduledTaskTrigger -Daily -At '08:00'
    # 10分ごとのトリガー（次の10分刻みから、繰り返しは実質無期限）
    $now = Get-Date; $next10 = $now.Date.AddMinutes([Math]::Floor($now.Minute / 10) * 10 + 10)
    $triggerHourly = New-ScheduledTaskTrigger -Once -At $next10 `
        -RepetitionInterval (New-TimeSpan -Minutes 10) `
        -RepetitionDuration (New-TimeSpan -Days 3650)
    Register-ScheduledTask -TaskName $TaskDaily -Action $action -Trigger @($triggerDaily, $triggerHourly) `
        -Settings $settings -Principal $principal -Description 'work-tools を GitHub から自動更新（毎日8時＋10分ごと、画面なし）' -Force -ErrorAction Stop | Out-Null
} catch {
    Write-Host "タスクスケジューラへの登録でエラーになりました: $($_.Exception.Message)"
    Write-Host 'schtasks.exe で登録し直します。'
    $cmd = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File \`"$repoUpdater\`" -Quiet"
    schtasks.exe /Create /TN $TaskLogon /TR $cmd /SC ONLOGON /DELAY 0002:00 /F | Out-Host
    $ok1 = ($LASTEXITCODE -eq 0)
    # schtasks は1タスクに複数トリガーを付けられないため、10分ごとで登録する
    # （10分ごとの実行に8時も含まれる）
    schtasks.exe /Create /TN $TaskDaily /TR $cmd /SC MINUTE /MO 10 /F | Out-Host
    $ok2 = ($LASTEXITCODE -eq 0)
    $registered = ($ok1 -and $ok2)
    if (-not $registered) {
        Write-Host ''
        Write-Host '自動更新の登録ができませんでした。'
        Write-Host 'setup.bat を右クリックして「管理者として実行」で、もう一度試してください。'
        Write-Host '（ツールの取得と初回更新自体は終わっています）'
        exit 1
    }
}

# ---- 4. デスクトップに「ツール更新」ボタンを置く（今すぐ反映したいとき用） ----
try {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $batPath = Join-Path $env:USERPROFILE 'work-tools\updater\update-tools.bat'
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut((Join-Path $desktop 'ツール更新.lnk'))
    $lnk.TargetPath = $batPath
    $lnk.WorkingDirectory = Split-Path -Parent $batPath
    $lnk.Description = 'work-tools を今すぐ GitHub から更新'
    $lnk.Save()
    Write-Host 'デスクトップに「ツール更新」を置きました（ダブルクリックで今すぐ更新）。'
} catch {
    Write-Host "「ツール更新」ボタンの作成に失敗しました: $($_.Exception.Message)"
}

Write-Host ''
Write-Host '=== セットアップ完了 ==='
Write-Host '自動更新を登録しました（ログオン時＋毎日8時＋10分ごと、画面は出ません）。'
Write-Host '作業者は何もしなくて大丈夫です。'
Write-Host "更新の記録（ログ）: $env:LOCALAPPDATA\work-tools-updater\update.log"
Write-Host '解除したいときは setup.bat に -Remove を付けて実行してください。'
exit 0
