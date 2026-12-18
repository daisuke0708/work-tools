param(
 [Parameter(Mandatory=$true)][string]$ScriptPath,
 [Parameter(Mandatory=$true)][string]$Token,
 [string]$ServerAAddressPrefix='192.168.10.',[string]$ServerAMonitorUrl='http://192.168.10.1:8080',
 [string]$ServerBAddressPrefix='192.168.20.',[string]$ServerBMonitorUrl='http://192.168.20.1:8080'
)
$ErrorActionPreference='Stop';$base='C:\ProgramData\OSDeploy';New-Item -ItemType Directory -Path $base -Force|Out-Null
$target=Join-Path $base 'postdeploy_pnp_check.ps1';Copy-Item $ScriptPath $target -Force;$cfg=Join-Path $base 'postcheck_config.json'
@{cells=@(@{server='A';address_prefix=$ServerAAddressPrefix;monitor_url=$ServerAMonitorUrl},@{server='B';address_prefix=$ServerBAddressPrefix;monitor_url=$ServerBMonitorUrl})}|ConvertTo-Json -Depth 5|Set-Content $cfg -Encoding UTF8
$arg="-NoProfile -ExecutionPolicy Bypass -File `"$target`" -Token `"$Token`" -ConfigPath `"$cfg`"";$action=New-ScheduledTaskAction -Execute 'PowerShell.exe' -Argument $arg;$trigger=New-ScheduledTaskTrigger -AtStartup;$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
Register-ScheduledTask -TaskName 'OSDeploy-PnPPostCheck' -Action $action -Trigger $trigger -Settings $settings -User 'SYSTEM' -RunLevel Highest -Force|Out-Null
Write-Host 'OSDeploy-PnPPostCheck を登録しました。タスク登録とPnP検査の即時実行は別操作です。'
