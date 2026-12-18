param(
 [Parameter(Mandatory=$true)][string]$OutputPath,
 [Parameter(Mandatory=$true)][string]$JobId,
 [Parameter(Mandatory=$true)][string]$FogHostId,
 [switch]$WindowsUpdateComplete,[switch]$OfficeChecked,[switch]$CommonSettingsChecked,
 [switch]$ApplyApprovedDrivers,[string]$ApprovedDriverPath='',
 [switch]$SysprepGeneralized,[string]$SysprepWaiverId=''
)
$ErrorActionPreference='Stop'
function Get-Problems { @(Get-CimInstance Win32_PnPEntity | ? {$_.ConfigManagerErrorCode -ne 0}) }
function Get-Code28 { @(Get-CimInstance Win32_PnPEntity | ? {$_.ConfigManagerErrorCode -eq 28}) }
function Normalize-Mac([string]$m){ ($m -replace '[^0-9A-Fa-f]','').ToUpperInvariant() }
$nic=Get-CimInstance Win32_NetworkAdapterConfiguration | ? {$_.MACAddress} | Select-Object -First 1
$bios=Get-CimInstance Win32_BIOS
$drvTask=Get-ScheduledTask -TaskName 'OSDeploy-DriverRemediation' -ErrorAction SilentlyContinue
$before=@(Get-Code28).Count;$driverOK=$true;$driverLog=''
if($ApplyApprovedDrivers){
 if(-not $ApprovedDriverPath -or -not (Test-Path $ApprovedDriverPath)){throw '承認済みDriver pathが無効です'}
 $driverLog=(& pnputil /add-driver "$ApprovedDriverPath\*.inf" /subdirs /install 2>&1|Out-String).Trim();$exit=$LASTEXITCODE
 & pnputil /scan-devices|Out-Null;Start-Sleep 3;$driverOK=(@(Get-Code28).Count -eq 0 -and $exit -in @(0,3010))
}
$secure='UNKNOWN';try{$secure=if(Confirm-SecureBootUEFI){'ON'}else{'OFF'}}catch{}
$problems=@(Get-Problems)
$r=[ordered]@{
 generated_at=(Get-Date).ToString('o');job_id=$JobId;host_name=$env:COMPUTERNAME;host_id=$FogHostId;serial=[string]$bios.SerialNumber;mac=Normalize-Mac([string]$nic.MACAddress);operator=$env:USERNAME
 windows_update_complete=[bool]$WindowsUpdateComplete;office_checked=[bool]$OfficeChecked;common_settings_checked=[bool]$CommonSettingsChecked
 driver_task_present=[bool]$drvTask;driver_apply_requested=[bool]$ApplyApprovedDrivers;driver_apply_success=$driverOK;approved_driver_path=$ApprovedDriverPath;before_missing_code28=$before;driver_install_log=$driverLog
 sysprep_generalized=$false;sysprep_waiver_id=$SysprepWaiverId;oobe_required=$false;secure_boot=$secure
 pnp_problem_count=$problems.Count;pnp_problem_devices=@($problems|select Name,PNPClass,DeviceID,ConfigManagerErrorCode)
}
$dir=Split-Path -Parent $OutputPath;if($dir){New-Item -ItemType Directory -Path $dir -Force|Out-Null}
$r|ConvertTo-Json -Depth 7|Set-Content $OutputPath -Encoding UTF8
Write-Host "Precheck出力: $OutputPath / Job=$JobId / Problems=$($r.pnp_problem_count) / SecureBoot=$secure / FinalSysprep=Capture予約後に実施"
