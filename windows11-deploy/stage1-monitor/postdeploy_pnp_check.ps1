param(
    [string]$Token = '',
    [string]$ConfigPath = 'C:\ProgramData\OSDeploy\postcheck_config.json',
    [int]$RetryCount = 18,
    [int]$RetrySeconds = 10
)
$ErrorActionPreference='Stop'
function Load-PostcheckConfig([string]$Path){if(-not(Test-Path -LiteralPath $Path)){throw "PostCheck設定ファイルがありません: $Path"};$cfg=Get-Content -LiteralPath $Path -Raw -Encoding UTF8|ConvertFrom-Json;if($null -eq $cfg.cells -or @($cfg.cells).Count -eq 0){throw 'cellsがありません'};return $cfg}
function Get-IdentityInfo {
  $serial='';try{$serial=[string](Get-CimInstance Win32_BIOS -ErrorAction Stop).SerialNumber}catch{}
  $mac='';try{$mac=[string](Get-NetAdapter -Physical -ErrorAction Stop|Where-Object Status -eq 'Up'|Select-Object -First 1 -ExpandProperty MacAddress)}catch{}
  return @{HostName=$env:COMPUTERNAME;Serial=$serial;Mac=$mac}
}
function Resolve-EndpointWithRetry($Config){
  for($attempt=1;$attempt -le $RetryCount;$attempt++){
    $ips=@(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue|Where-Object{$_.IPAddress -notlike '169.254.*' -and $_.IPAddress -ne '127.0.0.1'})
    foreach($cell in @($Config.cells)){foreach($ip in $ips){if($ip.IPAddress.StartsWith([string]$cell.address_prefix,[System.StringComparison]::OrdinalIgnoreCase)){return @{Server=([string]$cell.server).ToUpperInvariant();MonitorUrl=[string]$cell.monitor_url;LocalIp=$ip.IPAddress}}}}
    if($attempt -lt $RetryCount){Start-Sleep -Seconds $RetrySeconds}
  }
  throw '有効な管理/展開LAN IPv4を取得できません。APIPAは使用しません。'
}
function Invoke-Retry([scriptblock]$Action,[string]$Label){$last='';for($i=1;$i -le $RetryCount;$i++){try{return & $Action}catch{$last=$_.Exception.Message;if($i -lt $RetryCount){Start-Sleep -Seconds $RetrySeconds}}};throw "$Label 失敗: $last"}
$config=Load-PostcheckConfig $ConfigPath;$endpoint=Resolve-EndpointWithRetry $config;$id=Get-IdentityInfo
$headers=@{};if($Token){$headers['X-Postcheck-Token']=$Token}
$q='server='+[uri]::EscapeDataString($endpoint.Server)+'&host_name='+[uri]::EscapeDataString($id.HostName)+'&serial='+[uri]::EscapeDataString($id.Serial)+'&mac='+[uri]::EscapeDataString($id.Mac)
$context=Invoke-Retry {Invoke-RestMethod -Uri ($endpoint.MonitorUrl.TrimEnd('/')+'/api/deploy-context?'+$q) -Method Get -Headers $headers -TimeoutSec 8} '展開コンテキスト取得'
if(-not $context.ok){throw '現在の展開回を取得できません'};$dep=$context.deployment
& pnputil /scan-devices | Out-Null;Start-Sleep -Seconds 2
try{$problems=@(Get-CimInstance Win32_PnPEntity|Where-Object{$_.ConfigManagerErrorCode -ne 0});$pnp=if($problems.Count -eq 0){'OK'}else{'NG'};$result=if($problems.Count -eq 0){'SUCCESS'}else{'FAIL'};$err=if($problems.Count -eq 0){''}else{($problems|Select-Object -First 12 Name,PNPClass,DeviceID,ConfigManagerErrorCode|Format-Table -AutoSize|Out-String).Trim()}}catch{$pnp='NG';$result='FAIL';$err=$_.Exception.Message}
$body=@{deployment_id=[string]$dep.deployment_id;server=$endpoint.Server;host_name=$id.HostName;serial=$id.Serial;mac=$id.Mac;image_id=[string]$dep.image_id;image_name=[string]$dep.image_name;pnp=$pnp;result=$result;error=$err;pnp_checked_at=(Get-Date).ToString('o');check_id=([guid]::NewGuid().ToString())}|ConvertTo-Json -Depth 6
Invoke-Retry {Invoke-RestMethod -Uri ($endpoint.MonitorUrl.TrimEnd('/')+'/api/postcheck') -Method Post -ContentType 'application/json' -Headers $headers -Body $body -TimeoutSec 8|Out-Null} 'PnP結果送信'
Write-Host "PnP結果送信完了: $($dep.deployment_id) / $pnp / $result"
