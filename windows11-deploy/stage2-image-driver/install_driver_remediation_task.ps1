param(
 [Parameter(Mandatory=$true)][string]$ScriptPath,[string]$MonitorToken='',[string]$DriverApiToken='',
 [string]$ServerAAddressPrefix='192.168.10.',[string]$ServerAStage2Url='http://192.168.10.1:8081',[string]$ServerAMonitorUrl='http://192.168.10.1:8080',
 [string]$ServerBAddressPrefix='192.168.20.',[string]$ServerBStage2Url='http://192.168.20.1:8081',[string]$ServerBMonitorUrl='http://192.168.20.1:8080',
 [int]$RetryCount=18,[int]$RetrySeconds=10,[int]$MaxAutoReboots=1,[switch]$AutoRebootOn3010
)
$ErrorActionPreference='Stop';$base='C:\ProgramData\OSDeploy';New-Item -ItemType Directory -Path $base -Force|Out-Null
$target=Join-Path $base 'postdeploy_driver_remediation.ps1';Copy-Item $ScriptPath $target -Force;$configPath=Join-Path $base 'driver_remediation_config.json'
$config=@{auto_install_approved_inf=$true;retry_count=$RetryCount;retry_seconds=$RetrySeconds;max_auto_reboots=$MaxAutoReboots;auto_reboot_on_3010=[bool]$AutoRebootOn3010;driver_api_token=$DriverApiToken;cells=@(
 @{server='A';address_prefix=$ServerAAddressPrefix;stage2_url=$ServerAStage2Url;monitor_url=$ServerAMonitorUrl},
 @{server='B';address_prefix=$ServerBAddressPrefix;stage2_url=$ServerBStage2Url;monitor_url=$ServerBMonitorUrl})}
$config|ConvertTo-Json -Depth 6|Set-Content $configPath -Encoding UTF8
# Tokenを含む設定はSYSTEM/Administratorsのみ読めるようにする。
& icacls.exe $configPath /inheritance:r /grant:r 'SYSTEM:(F)' 'Administrators:(F)' | Out-Null
# 第2段階へ移行するときだけ第1段階タスクを置き換える。第2段階タスク自身は成功後も削除しない。展開回IDで一度だけ処理する。
Unregister-ScheduledTask -TaskName 'OSDeploy-PnPPostCheck' -Confirm:$false -ErrorAction SilentlyContinue
$arg="-NoProfile -ExecutionPolicy Bypass -File `"$target`" -Token `"$MonitorToken`" -ConfigPath `"$configPath`"";$action=New-ScheduledTaskAction -Execute 'PowerShell.exe' -Argument $arg;$trigger=New-ScheduledTaskTrigger -AtStartup;$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 45)
Register-ScheduledTask -TaskName 'OSDeploy-DriverRemediation' -Action $action -Trigger $trigger -Settings $settings -User 'SYSTEM' -RunLevel Highest -Force|Out-Null
Write-Host 'OSDeploy-DriverRemediation を永続タスクとして登録しました。展開回IDごとに一度だけ完了扱いにします。'
