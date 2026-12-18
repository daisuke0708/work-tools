@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "SELFDIR=%~dp0"
set "PS=powershell"
where pwsh >nul 2>nul && set "PS=pwsh"
"%PS%" -NoProfile -ExecutionPolicy Bypass -STA -Command "$log='%~dp0debug_log.txt'; $global:LogPath=$log; $s=[IO.File]::ReadAllText('%~f0',[Text.Encoding]::UTF8); $m=[char]35+'PSMARKER'; $i=$s.IndexOf($m); if($i -lt 0){ exit 1 }; $code=$s.Substring($i+$m.Length); try{ Invoke-Expression $code }catch{ ('ERR '+$_.Exception.Message) | Out-File $log -Append -Encoding utf8 }"
goto :eof
#PSMARKER
<#
 出荷前チェック（ノート用）
 - 案件設定を GitHub から取得（USBにローカルキャッシュ／オフライン時は前回値）
 - 一致=緑 / 不一致=赤 / 要目視=黄
 - カメラ・Word自動起動、フォルダ(画像/動画)は手動削除のみ
#>

function Log([string]$m) {
    try { Add-Content -LiteralPath $global:LogPath -Value ((Get-Date -Format 'HH:mm:ss.fff') + ' ' + $m) -Encoding UTF8 } catch {}
}
Log 'note: start'

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
try { Add-Type -AssemblyName Microsoft.VisualBasic } catch {}
try { [System.Windows.Forms.Application]::EnableVisualStyles() } catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

$global:mediaFiles = @()
$global:mediaDirs  = @()

$global:baseDir = $env:SELFDIR
if (-not $global:baseDir) { $global:baseDir = (Get-Location).Path }
if (-not $global:baseDir) { $global:baseDir = $PSScriptRoot }
if ($global:baseDir) { $global:baseDir = $global:baseDir.TrimEnd('\') }
$global:cacheDir = Join-Path $global:baseDir '設定キャッシュ'
try { if (-not (Test-Path $global:cacheDir)) { New-Item -ItemType Directory -Path $global:cacheDir -Force | Out-Null } } catch { $global:cacheDir = $global:baseDir }

# ===== GitHub設定（_github.json：owner/repo/branch/path） =====
$global:gh = @{ owner='daisuke0708'; repo='pc-casesnote'; branch='main'; path='cases' }
$ghCandidates = @(
    (Join-Path $global:baseDir '_github.json'),
    (Join-Path $global:baseDir 'データ\_github.json'),
    (Join-Path $global:baseDir '検査USB用\_github.json')
)
foreach ($ghPath in $ghCandidates) {
    if (Test-Path $ghPath) {
        try {
            $j = Get-Content -LiteralPath $ghPath -Raw -Encoding UTF8 | ConvertFrom-Json
            foreach ($k in 'owner','repo','branch','path') { if ($j.$k) { $global:gh[$k] = [string]$j.$k } }
            Log ('github config loaded: ' + $ghPath)
            break
        } catch { Log ('github config parse fail: ' + $_.Exception.Message) }
    }
}

function St([bool]$b) { if ($b) { 'OK' } else { 'NG' } }

# 筐体名の判定：メーカー別名でブランド照合。一致なら緑、型番相違や未確認は目視(黄)。赤は出さない
$global:MakerAlias = @{
    '東芝'='toshiba|dynabook'; 'toshiba'='toshiba|dynabook'; 'dynabook'='toshiba|dynabook'
    '富士通'='fujitsu|fmv'; 'fujitsu'='fujitsu|fmv'; 'fmv'='fujitsu|fmv'; 'lifebook'='fujitsu|fmv|lifebook'; 'esprimo'='fujitsu|fmv|esprimo'
    'nec'='nec'; 'エヌイーシー'='nec'; 'versapro'='nec|versapro'; 'mate'='nec|mate'
    'hp'='hp|hewlett'; 'hewlett'='hp|hewlett'; 'probook'='hp|probook'; 'elitebook'='hp|elitebook'; 'prodesk'='hp|prodesk'; 'elitedesk'='hp|elitedesk'
    'lenovo'='lenovo|thinkpad|thinkcentre'; 'thinkpad'='lenovo|thinkpad'; 'thinkcentre'='lenovo|thinkcentre'; 'ideapad'='lenovo|ideapad'
    'dell'='dell'; 'latitude'='dell|latitude'; 'optiplex'='dell|optiplex'; 'vostro'='dell|vostro'; 'inspiron'='dell|inspiron'
    'asus'='asus'; 'acer'='acer'; 'panasonic'='panasonic'; "let's"='panasonic'; 'letsnote'='panasonic'
    'microsoft'='microsoft|surface'; 'surface'='microsoft|surface'
}
function Judge-Model([string]$expected, [string]$maker, $cand, [string]$greenStatus) {
    $matchText = (($maker + ' ' + ($cand -join ' '))).ToLower()
    $exp = $expected.ToLower()
    $brandOk = $false
    foreach ($key in $global:MakerAlias.Keys) {
        if ($exp -match [regex]::Escape($key)) {
            if ($matchText -match $global:MakerAlias[$key]) { $brandOk = $true; break }
        }
    }
    $modelMiss = $false
    foreach ($tok in ($expected -split '[\s　/／|｜]+' | Where-Object { $_ })) {
        $tl = $tok.ToLower()
        if ($tl.Length -ge 4 -and $tl -match '\d' -and $tl -match '^[a-z0-9\-]+$') {
            if ($matchText -notmatch [regex]::Escape($tl)) { $modelMiss = $true }
        }
    }
    if ($brandOk -and -not $modelMiss) { return @{ Status = $greenStatus; Note = '' } }
    if ($brandOk -and $modelMiss)     { return @{ Status = 'MANUAL'; Note = '　（型番が指定と相違・目視で確認）' } }
    return @{ Status = 'MANUAL'; Note = '　（指定メーカー名を確認できず・目視で確認）' }
}

function Test-Tokens([string]$expected, [string]$actual) {
    if (-not $actual) { return $false }
    $tokens = $expected -split '[\s　]+' | Where-Object { $_ }
    $a = $actual.ToLower()
    foreach ($t in $tokens) { if ($a.IndexOf($t.ToLower()) -lt 0) { return $false } }
    return $true
}

function Get-ResLabel([int]$w, [int]$h) {
    if ($w -eq 1920 -and $h -eq 1080) { return 'FHD' }
    if (($w -eq 1366 -or $w -eq 1360) -and $h -eq 768) { return 'HD' }
    if ($w -eq 1600 -and $h -eq 900) { return 'HD+' }
    if ($w -eq 2560 -and $h -eq 1440) { return 'QHD' }
    if ($w -eq 3840 -and $h -eq 2160) { return '4K' }
    return "${w}x${h}"
}

function Get-CpuGen([string]$num) {
    $len = $num.Length
    if ($len -eq 5) { return [int]$num.Substring(0, 2) }
    elseif ($len -eq 4) {
        if ($num.Substring(0, 1) -eq '1') { return [int]$num.Substring(0, 2) }
        else { return [int]$num.Substring(0, 1) }
    }
    elseif ($len -eq 3) { return [int]$num.Substring(0, 1) }
    return 0
}

function Invoke-WithTimeout([scriptblock]$sb, [int]$sec) {
    try {
        $ps = [powershell]::Create()
        [void]$ps.AddScript($sb)
        $async = $ps.BeginInvoke()
        if ($async.AsyncWaitHandle.WaitOne([TimeSpan]::FromSeconds($sec))) {
            $out = $ps.EndInvoke($async)
            try { $ps.Dispose() } catch {}
            return @($out) | Select-Object -Last 1
        } else { return $null }
    } catch { return $null }
}

function Get-CaseList {
    $names = @()
    $gotIndex = $false
    $global:ghReachable = $false
    if ($global:gh.owner -and $global:gh.repo) {
        $idxUrl = "https://raw.githubusercontent.com/$($global:gh.owner)/$($global:gh.repo)/$($global:gh.branch)/$($global:gh.path)/_index.json?cb=" + [DateTime]::UtcNow.Ticks
        try {
            $t = (Invoke-WebRequest -Uri $idxUrl -Headers @{ 'User-Agent'='pc-check' } -UseBasicParsing -TimeoutSec 8).Content
            $arr = $t | ConvertFrom-Json
            if ($arr) { $names += @($arr | ForEach-Object { [string]$_ }) }
            $gotIndex = $true; $global:ghReachable = $true
        } catch { Log ('index fetch fail: ' + $_.Exception.Message) }
        if (-not $gotIndex) {
            $api = "https://api.github.com/repos/$($global:gh.owner)/$($global:gh.repo)/contents/$($global:gh.path)?ref=$($global:gh.branch)"
            try {
                $r = Invoke-RestMethod -Uri $api -Headers @{ 'User-Agent'='pc-check'; Accept='application/vnd.github+json' } -TimeoutSec 8
                $names += @($r | Where-Object { $_.name -match '\.json$' } | ForEach-Object { $_.name -replace '\.json$','' })
                $global:ghReachable = $true
            } catch { Log ('case list api fail: ' + $_.Exception.Message) }
        }
    }
    try { $names += (Get-ChildItem -LiteralPath $global:cacheDir -Filter '*.json' -File -ErrorAction SilentlyContinue | ForEach-Object { $_.BaseName }) } catch {}
    return @($names | Where-Object { $_ -and $_ -ne '_index' } | Select-Object -Unique | Sort-Object)
}

function Get-CaseConfig([string]$name) {
    $safe = ($name -replace '[\\/:*?"<>|]', '_')
    $cacheFile = Join-Path $global:cacheDir ($safe + '.json')
    $text = $null; $src = ''
    if ($global:gh.owner -and $global:gh.repo) {
        $raw = "https://raw.githubusercontent.com/$($global:gh.owner)/$($global:gh.repo)/$($global:gh.branch)/$($global:gh.path)/$safe.json?cb=" + [DateTime]::UtcNow.Ticks
        try {
            $text = (Invoke-WebRequest -Uri $raw -Headers @{ 'User-Agent'='pc-check' } -UseBasicParsing -TimeoutSec 12).Content
            $src = 'github'
        } catch { Log ('raw fetch fail: ' + $_.Exception.Message) }
    }
    if ($text) { try { $text | Out-File -LiteralPath $cacheFile -Encoding UTF8 } catch {} }
    elseif (Test-Path $cacheFile) { try { $text = Get-Content -LiteralPath $cacheFile -Raw -Encoding UTF8; $src = 'cache' } catch {} }
    if (-not $text) { return $null }
    try {
        $cfg = $text | ConvertFrom-Json
        Add-Member -InputObject $cfg -NotePropertyName '_src' -NotePropertyValue $src -Force
        return $cfg
    } catch { Log ('case json parse fail: ' + $_.Exception.Message); return $null }
}

function Get-Detection($item) {
    $type = $item.Type
    $expected = $item.Expected
    try {
        switch ($type) {

            'ManufacturerAny' {
                $cs  = Get-CimInstance Win32_ComputerSystem -OperationTimeoutSec 8 -ErrorAction Stop
                $csp = Get-CimInstance Win32_ComputerSystemProduct -OperationTimeoutSec 8 -ErrorAction SilentlyContinue
                $text = (@($cs.Manufacturer, $cs.Model, $cs.SystemFamily, $csp.Name, $csp.Version) -join ' ').ToLower()
                $detected = ("{0} {1}" -f $cs.Manufacturer, $cs.Model).Trim()
                $alias = @{
                    '東芝'='toshiba|dynabook'; 'toshiba'='toshiba|dynabook'; 'dynabook'='toshiba|dynabook'
                    '富士通'='fujitsu|fmv'; 'fujitsu'='fujitsu|fmv'
                    'nec'='nec'; 'エヌイーシー'='nec'
                    'hp'='hp|hewlett'; 'lenovo'='lenovo|thinkpad'; 'dell'='dell'
                    'asus'='asus'; 'acer'='acer'; 'panasonic'='panasonic|let''s'
                }
                $parts = $expected -split '[、,/／|｜]' | ForEach-Object { $_.Trim() } | Where-Object { $_ }
                $ok = $false; $matched = ''
                foreach ($p in $parts) {
                    $pl = $p.ToLower()
                    $pat = if ($alias.ContainsKey($pl)) { $alias[$pl] } else { [regex]::Escape($pl) }
                    if ($text -match $pat) { $ok = $true; $matched = $p; break }
                }
                $mark = if ($ok) { "　→ $matched" } else { '' }
                return @{ Detected = "$detected$mark"; Status = (St $ok) }
            }

            'Model' {
                $cs  = Get-CimInstance Win32_ComputerSystem -OperationTimeoutSec 8 -ErrorAction SilentlyContinue
                $csp = Get-CimInstance Win32_ComputerSystemProduct -OperationTimeoutSec 8 -ErrorAction SilentlyContinue
                $bios = Get-CimInstance Win32_BIOS -OperationTimeoutSec 8 -ErrorAction SilentlyContinue
                $cand = @($cs.Model, $csp.Version, $csp.Name, $cs.SystemFamily, $bios.SystemBiosVersion) |
                        ForEach-Object { if ($_) { ([string]$_).Trim() } } |
                        Where-Object { $_ -and ($_ -notmatch 'System Product Name|To be filled|O\.E\.M\.|Default string|^None$|^Not ') }
                $cand = @($cand | Select-Object -Unique)
                $maker = [string]$cs.Manufacturer
                $shown = ($cand -join ' / ')
                $shownFull = (($maker + ' ' + $shown)).Trim()
                if (-not $shownFull) { $shownFull = '(型名の情報なし)' }
                if (-not $expected) { return @{ Detected = $shownFull; Status = 'MANUAL' } }
                $r = Judge-Model $expected $maker $cand 'OK'
                return @{ Detected = ($shownFull + $r.Note); Status = $r.Status }
            }

            'CPU' {
                $name = (Get-CimInstance Win32_Processor -OperationTimeoutSec 8 -ErrorAction Stop | Select-Object -First 1).Name
                if (-not $expected) { return @{ Detected = $name; Status = 'OK' } }
                $ok = $true
                $fam = [regex]::Match($expected, 'i[3579]')
                if ($fam.Success -and ($name -notmatch $fam.Value)) { $ok = $false }
                $genWant = [regex]::Match($expected, '(\d+)\s*世代')
                if ($genWant.Success) {
                    $want = [int]$genWant.Groups[1].Value
                    $m = [regex]::Match($name, 'i[3579]-(\d{3,5})')
                    if ($m.Success) {
                        $gen = Get-CpuGen $m.Groups[1].Value
                        if ($expected -match '以上') { if ($gen -lt $want) { $ok = $false } } else { if ($gen -ne $want) { $ok = $false } }
                    } else { $ok = $false }
                }
                # 型番(例: 8500, 1135G7)が指定されていれば部分一致も確認
                $model = [regex]::Match($expected, 'i[3579]-?\s*([0-9]{3,5}[A-Za-z0-9]*)')
                if ($model.Success) {
                    $mdl = $model.Groups[1].Value
                    if ($name.ToLower().IndexOf($mdl.ToLower()) -lt 0) { $ok = $false }
                }
                return @{ Detected = $name; Status = (St $ok) }
            }

            'Memory' {
                $bytes = (Get-CimInstance Win32_PhysicalMemory -OperationTimeoutSec 8 -ErrorAction Stop | Measure-Object -Property Capacity -Sum).Sum
                $gb = [math]::Round($bytes / 1GB)
                if (-not $expected) { return @{ Detected = "$gb GB"; Status = 'OK' } }
                $want = [regex]::Match($expected, '(\d+)')
                if (-not $want.Success) { return @{ Detected = "$gb GB"; Status = 'MANUAL' } }
                $w = [int]$want.Value
                $ok = if ($expected -match '以上') { $gb -ge $w } else { $gb -eq $w }
                return @{ Detected = "$gb GB"; Status = (St $ok) }
            }

            'Disk' {
                $wantGB = [int]([regex]::Match($expected, '(\d+)').Value)
                $sysNum = $null
                try {
                    $sys = Get-CimInstance -Namespace 'root\Microsoft\Windows\Storage' -ClassName MSFT_Disk -OperationTimeoutSec 8 -ErrorAction Stop |
                           Where-Object { $_.IsSystem -eq $true -or $_.IsBoot -eq $true } | Select-Object -First 1
                    if ($sys) { $sysNum = [string]$sys.Number }
                } catch { Log ("Disk: MSFT_Disk failed: " + $_.Exception.Message) }
                $disks = $null
                try { $disks = Get-CimInstance -Namespace 'root\Microsoft\Windows\Storage' -ClassName MSFT_PhysicalDisk -OperationTimeoutSec 8 -ErrorAction Stop } catch { Log ("Disk: MSFT_PhysicalDisk failed: " + $_.Exception.Message) }
                $mediaMap = @{ 0 = 'Unspecified'; 3 = 'HDD'; 4 = 'SSD'; 5 = 'SCM' }
                $pick = $null
                if ($disks) {
                    $cand = $disks | Where-Object { [int]$_.BusType -ne 7 }
                    if (-not $cand) { $cand = $disks }
                    if ($sysNum) { $pick = $cand | Where-Object { [string]$_.DeviceId -eq $sysNum } | Select-Object -First 1 }
                    if (-not $pick) { $pick = $cand | Sort-Object Size -Descending | Select-Object -First 1 }
                }
                if (-not $pick) {
                    $wd = Get-CimInstance Win32_DiskDrive -OperationTimeoutSec 8 -ErrorAction SilentlyContinue | Where-Object { $_.InterfaceType -ne 'USB' } | Sort-Object Size -Descending | Select-Object -First 1
                    if ($wd) {
                        $g = [math]::Round($wd.Size / 1e9)
                        $st = if ($g -eq $wantGB) { 'MANUAL' } else { 'NG' }
                        return @{ Detected = "$g GB / 種別不明"; Status = $st }
                    }
                    throw "ストレージ情報取得不可"
                }
                $sizeGB = [math]::Round($pick.Size / 1e9)
                $mt = $mediaMap[[int]$pick.MediaType]; if (-not $mt) { $mt = 'Unspecified' }
                if ($mt -eq 'Unspecified' -and [int]$pick.BusType -eq 17) { $mt = 'SSD' }
                $detected = "$sizeGB GB / $mt"
                if (-not $expected) { return @{ Detected = $detected; Status = 'OK' } }
                $sizeOk = if ($expected -match '以上') { $sizeGB -ge $wantGB } else { ([math]::Abs($sizeGB - $wantGB) -le [math]::Max(8, $wantGB * 0.07)) }
                if ($mt -eq 'SSD')     { return @{ Detected = $detected; Status = (St $sizeOk) } }
                elseif ($mt -eq 'HDD') { return @{ Detected = $detected; Status = 'NG' } }
                else                   { return @{ Detected = $detected; Status = 'MANUAL' } }
            }

            'OS' {
                $os = Get-CimInstance Win32_OperatingSystem -OperationTimeoutSec 8 -ErrorAction Stop
                $ok = $true
                $disp = ''
                try { $disp = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -Name DisplayVersion -ErrorAction Stop).DisplayVersion } catch {}
                if ($expected) {
                    foreach ($k in '11','10') {   # エディション(Pro/Home)は判定に入れない
                        if (($expected -match $k) -and ($os.Caption -notmatch $k)) { $ok = $false }
                    }
                    if     (($expected -match '64') -and ($os.OSArchitecture -notmatch '64')) { $ok = $false }
                    elseif (($expected -match '32') -and ($os.OSArchitecture -notmatch '32')) { $ok = $false }
                    $vm = [regex]::Match($expected, '(\d\d)H(\d)')
                    if ($vm.Success -and $disp) {
                        $am = [regex]::Match($disp, '(\d\d)H(\d)')
                        if ($am.Success) {
                            $need = [int]$vm.Groups[1].Value * 10 + [int]$vm.Groups[2].Value
                            $actv = [int]$am.Groups[1].Value * 10 + [int]$am.Groups[2].Value
                            if     ($expected -match '以上') { if ($actv -lt $need) { $ok = $false } }
                            elseif ($expected -match '以下') { if ($actv -gt $need) { $ok = $false } }
                            else                            { if ($actv -ne $need) { $ok = $false } }
                        }
                    }
                }
                $act = '取得失敗'; $licOk = $false
                try {
                    $lic = Get-CimInstance -ClassName SoftwareLicensingProduct -OperationTimeoutSec 8 `
                             -Filter "ApplicationID='55c92734-d682-4d71-983e-d6ec3f16059f' AND PartialProductKey IS NOT NULL" -ErrorAction Stop
                    $licensed = $lic | Where-Object { $_.LicenseStatus -eq 1 } | Select-Object -First 1
                    if ($licensed) { $act = '認証済み'; $licOk = $true }
                    else {
                        $any = $lic | Select-Object -First 1
                        $code = if ($any) { [int]$any.LicenseStatus } else { -1 }
                        $map = @{ 0='未ライセンス'; 2='猶予'; 3='猶予'; 4='非正規猶予'; 5='通知(未認証)'; 6='延長猶予' }
                        $txt = if ($map.ContainsKey($code)) { $map[$code] } else { "状態$code" }
                        $act = "未認証($txt)"; $licOk = $false
                    }
                } catch { Log ("OS: license query failed: " + $_.Exception.Message); $act = '認証状態取得失敗'; $licOk = $false }
                $ok = $ok -and $licOk
                $detected = "$($os.Caption) / $($os.OSArchitecture)" + $(if ($disp) { " / $disp" } else { "" }) + " / ライセンス:$act"
                return @{ Detected = $detected; Status = (St $ok) }
            }

            'ScreenSize' {
                $want = [double]([regex]::Match($expected, '([\d.]+)').Value)
                $params = Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorBasicDisplayParams -OperationTimeoutSec 8 -ErrorAction Stop
                $p = $params | Where-Object { $_.MaxHorizontalImageSize -gt 0 } | Select-Object -First 1
                if (-not $p) { throw "サイズ取得不可" }
                $diag = [math]::Sqrt(([double]$p.MaxHorizontalImageSize * $p.MaxHorizontalImageSize) + ([double]$p.MaxVerticalImageSize * $p.MaxVerticalImageSize)) / 2.54
                $diagR = [math]::Round($diag, 1)
                $std = @(10.1, 11.6, 12.5, 13.3, 14.0, 15.6, 16.0, 17.3)
                $snap = ($std | Sort-Object { [math]::Abs($_ - $diag) })[0]
                $shown = if ([math]::Abs($snap - $diag) -le 0.7) { $snap } else { $diagR }
                return @{ Detected = "$shown インチ（実測 $diagR）"; Status = (St ($shown -eq $want)) }
            }

            'Resolution' {
                $vc = Get-CimInstance Win32_VideoController -OperationTimeoutSec 8 -ErrorAction Stop | Where-Object { $_.CurrentHorizontalResolution -gt 0 } | Select-Object -First 1
                $w = [int]$vc.CurrentHorizontalResolution
                $h = [int]$vc.CurrentVerticalResolution
                $cat = Get-ResLabel $w $h
                $e = $expected.ToUpper()
                $accept = @()
                if ($e -match '1920|FHD|フルHD') { $accept += 'FHD' }
                $e2 = ($e -replace 'フルHD','' -replace 'FHD','' -replace 'HD\+','')
                if ($e2 -match '1366|1360|HD')   { $accept += 'HD' }
                if ($e -match '1600|HD\+')       { $accept += 'HD+' }
                if ($e -match '2560|QHD|WQHD')   { $accept += 'QHD' }
                if ($e -match '3840|4K|UHD')     { $accept += '4K' }
                $accept = @($accept | Select-Object -Unique)
                if ($accept.Count -eq 0) {
                    $ok = (Test-Tokens $expected "${w}x${h}（$cat）"); $detected = "${w}x${h}（$cat）"
                } else {
                    $ok = ($accept -contains $cat); $detected = "${w}x${h}（$cat）／許容: " + ($accept -join '・')
                }
                return @{ Detected = $detected; Status = (St $ok) }
            }

            'Camera' {
                $cams = Get-CimInstance Win32_PnPEntity -OperationTimeoutSec 8 -ErrorAction Stop | Where-Object {
                    $_.PNPClass -in @('Camera','Image') -or $_.Name -match 'camera|webcam|カメラ'
                }
                $present = [bool]$cams
                $want = -not ($expected -match 'なし|無')
                if ($present) { $detected = "検出: " + (($cams | Select-Object -First 1).Name) + " ／ カメラアプリ起動（目視確認）" }
                else { $detected = "検出なし" }
                return @{ Detected = $detected; Status = (St ($present -eq $want)) }
            }

            'WiFi' {
                $want = -not ($expected -match 'なし|無')
                $ada = $null
                try {
                    $ada = Get-NetAdapter -ErrorAction Stop | Where-Object {
                        $_.InterfaceDescription -match 'Wireless|Wi-Fi|802\.11|WLAN' -or $_.Name -match 'Wi-Fi|Wireless|WLAN'
                    } | Select-Object -First 1
                } catch {}
                if (-not $ada) {
                    $ada = Get-CimInstance Win32_NetworkAdapter -OperationTimeoutSec 8 -ErrorAction SilentlyContinue | Where-Object {
                        $_.Name -match 'Wireless|Wi-Fi|802\.11|WLAN' -or $_.NetConnectionID -match 'Wi-Fi|Wireless'
                    } | Select-Object -First 1
                }
                $present = [bool]$ada
                if ($present) { $desc = if ($ada.InterfaceDescription) { $ada.InterfaceDescription } elseif ($ada.Name) { $ada.Name } else { '無線アダプター' }; $detected = "無線LANあり: $desc" }
                else { $detected = "無線LANアダプター未搭載" }
                return @{ Detected = $detected; Status = (St ($present -eq $want)) }
            }

            'WiredLan' {
                $want = -not ($expected -match 'なし|無')
                $eth = $null
                try {
                    $eth = Get-NetAdapter -Physical -ErrorAction Stop | Where-Object {
                        ($_.InterfaceDescription -notmatch 'Wireless|Wi-Fi|802\.11|WLAN|Bluetooth') -and ($_.Name -notmatch 'Wi-Fi|Wireless|WLAN|Bluetooth')
                    } | Select-Object -First 1
                } catch {}
                if (-not $eth) {
                    $eth = Get-CimInstance Win32_NetworkAdapter -OperationTimeoutSec 8 -ErrorAction SilentlyContinue | Where-Object {
                        $_.PhysicalAdapter -eq $true -and ($_.Name -match 'Ethernet|GBE|Gigabit|Realtek PCIe|I219|I211|RTL8|Family Controller') -and ($_.Name -notmatch 'Wireless|Wi-Fi|WLAN|Bluetooth')
                    } | Select-Object -First 1
                }
                $present = [bool]$eth
                if ($present) { $desc = if ($eth.InterfaceDescription) { $eth.InterfaceDescription } elseif ($eth.Name) { $eth.Name } else { '有線LAN' }; $detected = "有線LANあり: $desc" }
                else { $detected = "有線LANアダプター未検出" }
                return @{ Detected = $detected; Status = (St ($present -eq $want)) }
            }

            'Bluetooth' {
                $want = -not ($expected -match 'なし|無')
                $bt = $null
                try { $bt = Get-CimInstance Win32_PnPEntity -OperationTimeoutSec 8 -ErrorAction Stop | Where-Object { $_.PNPClass -eq 'Bluetooth' -or $_.Name -match 'Bluetooth' } | Select-Object -First 1 } catch {}
                $present = [bool]$bt
                if ($present) { $nm = if ($bt.Name) { $bt.Name } else { 'Bluetoothデバイス' }; $detected = "Bluetoothあり: $nm" }
                else { $detected = "Bluetooth未搭載" }
                return @{ Detected = $detected; Status = (St ($present -eq $want)) }
            }

            'Battery' {
                $bat = Get-CimInstance Win32_Battery -OperationTimeoutSec 8 -ErrorAction Stop | Select-Object -First 1
                if (-not $bat) { return @{ Detected = 'バッテリー検出なし'; Status = 'NG' } }
                $pct = [int]$bat.EstimatedChargeRemaining
                $min = 50
                $mm = [regex]::Match($expected, '(\d+)')
                if ($mm.Success) { $min = [int]$mm.Value }
                return @{ Detected = "$pct %"; Status = (St ($pct -ge $min)) }
            }

            'BatteryHealth' {
                $min = 40
                $mm = [regex]::Match($expected, '(\d+)')
                if ($mm.Success) { $min = [int]$mm.Value }
                $cap = Invoke-WithTimeout {
                    $design = 0.0; $full = 0.0; $src = ''; $err = ''
                    try {
                        $s = Get-CimInstance -Namespace root\wmi -ClassName BatteryStaticData -ErrorAction Stop | Select-Object -First 1
                        $f = Get-CimInstance -Namespace root\wmi -ClassName BatteryFullChargedCapacity -ErrorAction Stop | Select-Object -First 1
                        $design = [double]$s.DesignedCapacity; $full = [double]$f.FullChargedCapacity; $src = 'wmi'
                    } catch { $err = $_.Exception.Message }
                    if ($design -le 0 -or $full -le 0) {
                        try {
                            $out = Join-Path $env:TEMP ('br_' + [guid]::NewGuid().ToString('N') + '.xml')
                            & powercfg /batteryreport /output $out /xml 2>$null | Out-Null
                            if (Test-Path $out) {
                                $xml = Get-Content -Raw -LiteralPath $out -ErrorAction Stop
                                Remove-Item -LiteralPath $out -ErrorAction SilentlyContinue
                                $dm = [regex]::Match($xml, '<DesignCapacity>(\d+)</DesignCapacity>')
                                $fm = [regex]::Match($xml, '<FullChargeCapacity>(\d+)</FullChargeCapacity>')
                                if ($dm.Success -and $fm.Success) { $design = [double]$dm.Groups[1].Value; $full = [double]$fm.Groups[1].Value; $src = 'powercfg' }
                            }
                        } catch { $err = $err + ' / powercfg:' + $_.Exception.Message }
                    }
                    [pscustomobject]@{ Design = $design; Full = $full; Src = $src; Err = $err }
                } 20
                if ($null -eq $cap) { Log 'BatteryHealth: timeout'; return @{ Detected = '取得不可：タイムアウト（要目視）'; Status = 'MANUAL' } }
                $design = [double]$cap.Design; $fullcap = [double]$cap.Full
                if ($design -le 0 -or $fullcap -le 0) { Log ("BatteryHealth: 取得不可 src=" + $cap.Src + " err=" + $cap.Err); return @{ Detected = '取得不可（要目視）'; Status = 'MANUAL' } }
                $health = [math]::Round(($fullcap / $design) * 100)
                $detected = "$health %（満充電 $([int]$fullcap) / 設計 $([int]$design) mWh）"
                return @{ Detected = $detected; Status = (St ($health -ge $min)) }
            }

            'MediaFolder' {
                $imgExt = @('.jpg','.jpeg','.png','.gif','.bmp','.tif','.tiff','.heic','.heif','.webp','.raw','.cr2','.nef','.arw','.dng')
                $vidExt = @('.mp4','.mov','.avi','.wmv','.mkv','.m4v','.mpg','.mpeg','.3gp','.flv','.webm','.ts','.m2ts')
                $exts = @($imgExt + $vidExt)
                $roots = @()
                foreach ($b in @($env:USERPROFILE, $env:PUBLIC)) {
                    if (-not $b) { continue }
                    foreach ($sub in 'Desktop','Documents','Downloads','Pictures','Videos') {
                        $p = Join-Path $b $sub
                        if (Test-Path $p) { $roots += $p }
                    }
                }
                $found = @()
                foreach ($rt in $roots) {
                    try {
                        $fs = Get-ChildItem -LiteralPath $rt -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $exts -contains $_.Extension.ToLower() }
                        if ($fs) { $found += $fs }
                    } catch {}
                }
                $found = @($found)
                $cnt = $found.Count
                # 自動削除はしない。検出のみ。削除は下のボタンから手動（確認あり・ごみ箱へ）
                $global:mediaFiles = @($found | ForEach-Object { $_.FullName })
                $global:mediaDirs  = @($found | ForEach-Object { $_.DirectoryName } | Select-Object -Unique)
                if ($cnt -eq 0) { return @{ Detected = '画像・動画なし（クリーン）'; Status = 'OK' } }
                $sample = (@($found | Select-Object -First 3 | ForEach-Object { $_.Name }) -join '、')
                return @{ Detected = "データ有り: ${cnt}件（例: $sample）※下のボタンで場所を開く/ごみ箱へ削除"; Status = 'NG' }
            }

            'DeviceManager' {
                $bad = Get-CimInstance Win32_PnPEntity -OperationTimeoutSec 8 -ErrorAction Stop | Where-Object {
                    $_.ConfigManagerErrorCode -ne $null -and [int]$_.ConfigManagerErrorCode -ne 0 -and [int]$_.ConfigManagerErrorCode -ne 22
                }
                $n = @($bad).Count
                if ($n -eq 0) { return @{ Detected = '注意マークなし（デバイス正常）'; Status = 'OK' } }
                $names = (@($bad) | Select-Object -First 3 | ForEach-Object { $_.Name }) -join '、'
                return @{ Detected = "注意あり ${n}件: $names"; Status = 'NG' }
            }

            'GPU' {
                $vcs = Get-CimInstance Win32_VideoController -OperationTimeoutSec 8 -ErrorAction Stop
                $real = $vcs | Where-Object { $_.Name -and ($_.Name -notmatch 'Basic Display|Basic Render|標準 VGA|Standard VGA|Remote Display|RDP|Mirror|DameWare') }
                if ($real) {
                    $names = (@($real | ForEach-Object { $_.Name }) -join '、')
                    return @{ Detected = "GPUあり: $names"; Status = 'OK' }
                } elseif ($vcs) { return @{ Detected = 'GPU未認識/ドライバ未導入（基本ディスプレイ等）'; Status = 'MANUAL' } }
                else { return @{ Detected = 'ディスプレイアダプター検出なし'; Status = 'MANUAL' } }
            }

            'OfficeLaunch' { return @{ Detected = 'Word自動起動（認証は目視・総合判定には含めません）'; Status = 'INFO' } }
            'Manual'  { return @{ Detected = '—（目視で確認）'; Status = 'MANUAL' } }
            default   { return @{ Detected = '未対応'; Status = 'MANUAL' } }
        }
    } catch {
        Log ("Get-Detection [$type] EX: " + $_.Exception.Message)
        return @{ Detected = '自動取得できませんでした（目視確認）'; Status = 'MANUAL' }
    }
}

function Set-RowColor($row, $status) {
    switch ($status) {
        'OK'      { $bg = [System.Drawing.Color]::FromArgb(200, 230, 201); $fg = [System.Drawing.Color]::FromArgb(20, 90, 30) }
        'NG'      { $bg = [System.Drawing.Color]::FromArgb(255, 205, 210); $fg = [System.Drawing.Color]::FromArgb(150, 20, 20) }
        'MANUAL'  { $bg = [System.Drawing.Color]::FromArgb(255, 236, 179); $fg = [System.Drawing.Color]::FromArgb(120, 80, 0) }
        'INFO'    { $bg = [System.Drawing.Color]::White;                  $fg = [System.Drawing.Color]::FromArgb(40, 40, 40) }
        'PENDING' { $bg = [System.Drawing.Color]::FromArgb(238, 238, 238); $fg = [System.Drawing.Color]::FromArgb(120, 120, 120) }
        default   { $bg = [System.Drawing.Color]::White; $fg = [System.Drawing.Color]::Black }
    }
    $row.DefaultCellStyle.BackColor = $bg; $row.DefaultCellStyle.ForeColor = $fg
    $row.DefaultCellStyle.SelectionBackColor = $bg; $row.DefaultCellStyle.SelectionForeColor = $fg
}

function Truthy($v, [bool]$default) {
    if ($null -eq $v) { return $default }
    if ($v -is [bool]) { return $v }
    return ("$v" -match 'true|1|あり|有|on|yes')
}

function Build-Spec($cfg) {
    $spec = @()
    if ($cfg.manufacturer) { $spec += @{ Key='メーカー'; Expected=[string]$cfg.manufacturer; Type='ManufacturerAny' } }
    if ($cfg.model) { $spec += @{ Key='筐体名(型名/品名)'; Expected=[string]$cfg.model; Type='Model' } }
    $spec += @{ Key='CPU';    Expected=[string]$cfg.cpu; Type='CPU' }
    $memExp = ''; if ($cfg.memory) { $memExp = "$([string]$cfg.memory) GB" } elseif ($cfg.memoryGB) { $memExp = "$([int]$cfg.memoryGB) GB" }
    $spec += @{ Key='メモリ'; Expected=$memExp; Type='Memory' }
    $ssdExp = ''
    if ($cfg.ssd) { $ssdExp = [string]$cfg.ssd } elseif ($cfg.ssdGB) { $ssdExp = [string][int]$cfg.ssdGB }
    $ssdNum = 0; [void][int]::TryParse(([regex]::Match($ssdExp,'(\d+)').Value), [ref]$ssdNum)
    if ($ssdNum -gt 0) { $spec += @{ Key='SSD'; Expected=("$ssdExp GB"); Type='Disk' } }
    $spec += @{ Key='OS'; Expected=[string]$cfg.os; Type='OS' }
    if ($cfg.screenSize) { $spec += @{ Key='モニターサイズ'; Expected="$([string]$cfg.screenSize)インチ"; Type='ScreenSize' } }
    if ($cfg.resolution) { $spec += @{ Key='解像度'; Expected=[string]$cfg.resolution; Type='Resolution' } }
    if (Truthy $cfg.gpu $true) { $spec += @{ Key='GPU'; Expected='あり（内蔵可）'; Type='GPU' } }
    if (Truthy $cfg.camera $true) { $spec += @{ Key='カメラ'; Expected='あり'; Type='Camera' } }
    if (Truthy $cfg.bluetooth $false) { $spec += @{ Key='Bluetooth'; Expected='あり'; Type='Bluetooth' } }
    if (Truthy $cfg.wiredLan $false) { $spec += @{ Key='有線LAN'; Expected='あり'; Type='WiredLan' } }
    $chg = 50; if ($cfg.chargeMin) { $chg = [int]$cfg.chargeMin }
    $spec += @{ Key='バッテリー充電残量'; Expected="${chg}%以上"; Type='Battery' }
    if (Truthy $cfg.wifi $true) { $spec += @{ Key='無線WiFi'; Expected='あり'; Type='WiFi' } }
    $spec += @{ Key='フォルダ確認(画像/動画)'; Expected='データ無し（有れば手動削除）'; Type='MediaFolder' }
    $spec += @{ Key='デバイス状態(デバマネ)'; Expected='注意マークなし'; Type='DeviceManager' }
    $bh = 40; if ($cfg.batteryHealthMin) { $bh = [int]$cfg.batteryHealthMin }
    $spec += @{ Key='バッテリー健康度'; Expected="${bh}%以上"; Type='BatteryHealth' }
    # Office は案件で「あり」のときだけWord起動（白文字・総合判定には含めない）
    if (Truthy $cfg.office $false) { $spec += @{ Key='Office（起動のみ）'; Expected='Word自動起動'; Type='OfficeLaunch' } }
    return ,$spec
}

# ================= 案件選択 =================
function Select-Case {
    $names = @(Get-CaseList)   # ここで $global:ghReachable が決まる
    $lastPath = Join-Path $global:baseDir '_last_case.txt'
    $last = $null
    if (Test-Path $lastPath) { try { $last = (Get-Content -LiteralPath $lastPath -Raw -Encoding UTF8).Trim() } catch {} }
    # オフライン（GitHubに繋がらない）で前回案件のキャッシュがあれば、選択画面を出さず前回案件を自動採用
    if (-not $global:ghReachable -and $last) {
        $safeL = ($last -replace '[\\/:*?"<>|]','_')
        $cfL = Join-Path $global:cacheDir ($safeL + '.json')
        if (Test-Path $cfL) { Log ('offline: auto last case = ' + $last); return $last }
    }
    $f = New-Object System.Windows.Forms.Form
    $f.Text = '案件を選択（ノート）'; $f.StartPosition = 'CenterScreen'
    $f.Size = New-Object System.Drawing.Size(560, 240); $f.BackColor = [System.Drawing.Color]::White
    $f.Font = New-Object System.Drawing.Font('Yu Gothic UI', 12); $f.TopMost = $true
    $f.FormBorderStyle = 'FixedDialog'; $f.MaximizeBox = $false; $f.MinimizeBox = $false
    $lbl = New-Object System.Windows.Forms.Label
    $lbl.Text = '案件名（GitHubから取得します）:'; $lbl.SetBounds(20, 18, 500, 26); $f.Controls.Add($lbl)
    $cmb = New-Object System.Windows.Forms.ComboBox
    $cmb.DropDownStyle = 'DropDown'; $cmb.SetBounds(20, 50, 500, 32); $f.Controls.Add($cmb)
    foreach ($n in $names) { [void]$cmb.Items.Add($n) }
    if ($last) { $cmb.Text = $last }
    if (-not $cmb.Text -and $cmb.Items.Count -gt 0) { $cmb.SelectedIndex = 0 }
    $info = New-Object System.Windows.Forms.Label
    $info.SetBounds(20, 90, 500, 24); $info.ForeColor = [System.Drawing.Color]::FromArgb(90,90,90)
    $g = $global:gh; $info.Text = "リポジトリ: $($g.owner)/$($g.repo)  ($($g.branch)/$($g.path))"
    $f.Controls.Add($info)
    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = '検査開始'; $ok.SetBounds(300, 128, 100, 44)
    $ok.Font = New-Object System.Drawing.Font('Yu Gothic UI', 12, [System.Drawing.FontStyle]::Bold)
    $ok.BackColor = [System.Drawing.Color]::FromArgb(56,142,60); $ok.ForeColor = [System.Drawing.Color]::White
    $f.Controls.Add($ok)
    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = '閉じる'; $cancel.SetBounds(420, 128, 100, 44); $f.Controls.Add($cancel)
    $global:selCase = $null
    $ok.Add_Click({
        $nm = $cmb.Text.Trim()
        if (-not $nm) { [System.Windows.Forms.MessageBox]::Show('案件名を入力してください。','案件') | Out-Null; return }
        $global:selCase = $nm
        try { $nm | Out-File -LiteralPath $lastPath -Encoding UTF8 } catch {}
        $f.Close()
    })
    $cancel.Add_Click({ $global:selCase = $null; $f.Close() })
    $f.AcceptButton = $ok; $f.CancelButton = $cancel
    [void]$f.ShowDialog()
    return $global:selCase
}

# ================= メイン =================
try {
    $caseName = Select-Case
    if (-not $caseName) { Log 'note: cancelled'; return }
    $cfg = Get-CaseConfig $caseName
    if (-not $cfg) {
        [System.Windows.Forms.MessageBox]::Show("案件『$caseName』の設定を取得できませんでした。`nネット接続・_github.json・案件名をご確認ください。","取得エラー",'OK','Error') | Out-Null
        return
    }
    $srcLabel = if ($cfg._src -eq 'github') { 'GitHubから取得' } elseif ($cfg._src -eq 'cache') { 'キャッシュ（前回値）' } else { '' }
    $Spec = Build-Spec $cfg
    $global:officeOn = @($Spec | Where-Object { $_.Type -eq 'OfficeLaunch' }).Count -gt 0

    $form = New-Object System.Windows.Forms.Form
    $form.Text = "出荷前チェック（ノート） - $caseName"
    $form.StartPosition = 'CenterScreen'
    $form.Size = New-Object System.Drawing.Size(960, 820)
    $form.WindowState = [System.Windows.Forms.FormWindowState]::Maximized
    $form.BackColor = [System.Drawing.Color]::White
    $form.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
    $form.TopMost = $true
    $form.Add_Shown({ $form.Activate() })

    $global:camYieldTimer = $null
    $launchCam = {
        try {
            $cs = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam'
            New-Item -Path $cs -Force -ErrorAction SilentlyContinue | Out-Null
            Set-ItemProperty -Path $cs -Name 'Value' -Value 'Allow' -ErrorAction SilentlyContinue
            New-Item -Path "$cs\NonPackaged" -Force -ErrorAction SilentlyContinue | Out-Null
            Set-ItemProperty -Path "$cs\NonPackaged" -Name 'Value' -Value 'Allow' -ErrorAction SilentlyContinue
            $csm = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam'
            Set-ItemProperty -Path $csm -Name 'Value' -Value 'Allow' -ErrorAction SilentlyContinue
        } catch { Log ("Camera consent set failed: " + $_.Exception.Message) }
        try { Start-Process 'microsoft.windows.camera:' -ErrorAction Stop }
        catch { try { Start-Process explorer.exe 'shell:appsFolder\Microsoft.WindowsCamera_8wekyb3d8bbwe!App' -ErrorAction Stop } catch {} }
        try { $form.TopMost = $false } catch {}
        if ($global:camYieldTimer) { try { $global:camYieldTimer.Stop(); $global:camYieldTimer.Dispose() } catch {} }
        $global:camYieldTimer = New-Object System.Windows.Forms.Timer
        $global:camYieldTimer.Interval = 9000
        $global:camYieldTimer.Add_Tick({ try { $form.TopMost = $true; $form.Activate() } catch {}; $global:camYieldTimer.Stop() })
        $global:camYieldTimer.Start()
    }

    $launchOffice = {
        $word = $null
        foreach ($p in @(
            "$env:ProgramFiles\Microsoft Office\root\Office16\WINWORD.EXE",
            "${env:ProgramFiles(x86)}\Microsoft Office\root\Office16\WINWORD.EXE",
            "$env:ProgramFiles\Microsoft Office\Office16\WINWORD.EXE",
            "${env:ProgramFiles(x86)}\Microsoft Office\Office16\WINWORD.EXE"
        )) { if (Test-Path $p) { $word = $p; break } }
        $launched = $false
        if ($word) { try { Start-Process $word; $launched = $true } catch {} }
        if (-not $launched) { try { Start-Process 'winword' -ErrorAction Stop; $launched = $true } catch {} }
        if ($launched) {
            try { $form.TopMost = $false } catch {}
            if ($global:camYieldTimer) { try { $global:camYieldTimer.Stop(); $global:camYieldTimer.Dispose() } catch {} }
            $global:camYieldTimer = New-Object System.Windows.Forms.Timer
            $global:camYieldTimer.Interval = 9000
            $global:camYieldTimer.Add_Tick({ try { $form.TopMost = $true; $form.Activate() } catch {}; $global:camYieldTimer.Stop() })
            $global:camYieldTimer.Start()
        } else { Log 'Office: Word not found' }
    }

    $root = New-Object System.Windows.Forms.TableLayoutPanel
    $root.Dock = 'Fill'; $root.ColumnCount = 1; $root.RowCount = 4
    [void]$root.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::Absolute, 66)))
    [void]$root.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::Percent, 100)))
    [void]$root.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::AutoSize)))
    [void]$root.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::Absolute, 56)))
    $form.Controls.Add($root)

    $banner = New-Object System.Windows.Forms.Label
    $banner.Dock = 'Fill'; $banner.TextAlign = 'MiddleCenter'
    $banner.Font = New-Object System.Drawing.Font('Yu Gothic UI', 20, [System.Drawing.FontStyle]::Bold)
    $banner.Text = "確認中… しばらくお待ちください（$srcLabel）"
    $banner.BackColor = [System.Drawing.Color]::FromArgb(66, 110, 180); $banner.ForeColor = [System.Drawing.Color]::White
    $root.Controls.Add($banner, 0, 0)

    $grid = New-Object System.Windows.Forms.DataGridView
    $grid.Dock = 'Fill'; $grid.AllowUserToAddRows = $false; $grid.AllowUserToDeleteRows = $false
    $grid.ReadOnly = $true; $grid.RowHeadersVisible = $false; $grid.AllowUserToResizeRows = $false
    $grid.MultiSelect = $false; $grid.AutoSizeColumnsMode = 'Fill'
    $grid.ColumnHeadersHeightSizeMode = 'DisableResizing'; $grid.ColumnHeadersHeight = 42
    $grid.Font = New-Object System.Drawing.Font('Yu Gothic UI', 12)
    $grid.ColumnHeadersDefaultCellStyle.Font = New-Object System.Drawing.Font('Yu Gothic UI', 12, [System.Drawing.FontStyle]::Bold)
    $grid.ColumnCount = 4
    $grid.Columns[0].HeaderText = '項目'; $grid.Columns[1].HeaderText = '条件（指定）'
    $grid.Columns[2].HeaderText = '実機の値'; $grid.Columns[3].HeaderText = '判定'
    $grid.Columns[0].FillWeight = 52; $grid.Columns[1].FillWeight = 60
    $grid.Columns[2].FillWeight = 112; $grid.Columns[3].FillWeight = 40
    $root.Controls.Add($grid, 0, 1)

    foreach ($item in $Spec) {
        $idx = $grid.Rows.Add($item.Key, $item.Expected, '確認中…', '…')
        Set-RowColor $grid.Rows[$idx] 'PENDING'
        $grid.Rows[$idx].DefaultCellStyle.Font = New-Object System.Drawing.Font('Yu Gothic UI', 12, [System.Drawing.FontStyle]::Bold)
        $grid.Rows[$idx].Height = 38
    }

    $note = New-Object System.Windows.Forms.Label
    $note.Dock = 'Fill'; $note.AutoSize = $false; $note.Height = 128
    $note.Padding = New-Object System.Windows.Forms.Padding(12, 6, 12, 6)
    $note.Font = New-Object System.Drawing.Font('Yu Gothic UI', 9.5)
    $note.ForeColor = [System.Drawing.Color]::FromArgb(70, 70, 70)
    $deliv = ''
    if ($cfg.delivery) { $deliv += "納品先: $($cfg.delivery)　" }
    if ($cfg.contents) { $deliv += "納品内容: $($cfg.contents)" }
    $note.Text = @"
【一致=緑／不一致=赤／要目視=黄】　【カメラ】検出時に自動起動（許可も自動）。映像が映るか目視で確認（下の「カメラ起動」で再表示）。起動中の約9秒だけ前面を譲り、その後最前面に戻ります。
【無線/有線LAN・Bluetooth】アダプター搭載で緑／未搭載は赤（USB子機を挿していれば緑）。　【SSD】内蔵の起動ディスクを判定、容量一致かつSSDで緑。
【フォルダ確認】画像・動画を検査。有れば件数を表示（自動削除しません）。削除は下の「画像/動画を削除(ごみ箱)」で確認後に実行。
【バッテリー健康度】満充電÷設計。既定40%以上で緑（案件で変更可）。取得不可は黄。　【Office】ありの案件はWord自動起動（認証は目視）。
【物理確認（対象外）】ケースのネジ・AC・付属品・$deliv は目視で確認してください。
"@
    $root.Controls.Add($note, 0, 2)

    $panel = New-Object System.Windows.Forms.Panel; $panel.Dock = 'Fill'
    $btn = New-Object System.Windows.Forms.Button
    $btn.Text = '閉じる (Esc)'; $btn.Width = 150; $btn.Height = 40; $btn.Dock = 'Right'
    $btn.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
    $btn.Add_Click({ $form.Close() })
    $camBtn = New-Object System.Windows.Forms.Button
    $camBtn.Text = 'カメラ起動(&C)'; $camBtn.Width = 140; $camBtn.Height = 40; $camBtn.Dock = 'Left'
    $camBtn.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
    $camBtn.Add_Click({ & $launchCam })
    $openBtn = New-Object System.Windows.Forms.Button
    $openBtn.Text = '画像/動画の場所を開く(&O)'; $openBtn.Width = 200; $openBtn.Height = 40; $openBtn.Dock = 'Left'
    $openBtn.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
    $openBtn.Add_Click({
        if (@($global:mediaDirs).Count -eq 0) { [System.Windows.Forms.MessageBox]::Show('画像・動画は見つかっていません。','情報') | Out-Null; return }
        foreach ($d in $global:mediaDirs) { try { Start-Process explorer.exe $d } catch {} }
    })
    $delBtn = New-Object System.Windows.Forms.Button
    $delBtn.Text = '画像/動画を削除(ごみ箱)(&D)'; $delBtn.Width = 210; $delBtn.Height = 40; $delBtn.Dock = 'Left'
    $delBtn.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
    $delBtn.Add_Click({
        $n = @($global:mediaFiles).Count
        if ($n -eq 0) { [System.Windows.Forms.MessageBox]::Show('削除対象（画像・動画）はありません。','情報') | Out-Null; return }
        $r = [System.Windows.Forms.MessageBox]::Show("検出した画像・動画 $n 件を『ごみ箱』へ移動します。（後で復元できます）`n`nよろしいですか？", "削除の確認", 'YesNo', 'Warning')
        if ($r -ne 'Yes') { return }
        $ok = 0; $ng = 0
        foreach ($fp in $global:mediaFiles) {
            try { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($fp, 'OnlyErrorDialogs', 'SendToRecycleBin'); $ok++ } catch { $ng++ }
        }
        [System.Windows.Forms.MessageBox]::Show("ごみ箱へ移動: $ok 件 ／ 失敗: $ng 件", "削除結果") | Out-Null
    })
    $panel.Controls.Add($btn); $panel.Controls.Add($camBtn); $panel.Controls.Add($openBtn); $panel.Controls.Add($delBtn)
    $root.Controls.Add($panel, 0, 3)
    $form.CancelButton = $btn

    $script:idx = 0
    $script:results = @()
    $script:timer = New-Object System.Windows.Forms.Timer
    $script:timer.Interval = 15
    $script:timer.Add_Tick({
        $script:timer.Stop()
        if ($script:idx -lt $Spec.Count) {
            $item = $Spec[$script:idx]
            $d = Get-Detection $item
            $row = $grid.Rows[$script:idx]
            $row.Cells[2].Value = $d.Detected
            $judge = switch ($d.Status) { 'OK' {'○ 一致'} 'NG' {'× 不一致'} 'MANUAL' {'要 目視'} 'INFO' {'Word起動'} default { $d.Status } }
            $row.Cells[3].Value = $judge
            Set-RowColor $row $d.Status
            if ($item.Type -eq 'Camera' -and $d.Status -eq 'OK') { try { & $launchCam } catch {} }
            $script:results += [PSCustomObject]@{ Status = $d.Status }
            $script:idx++
            $grid.FirstDisplayedScrollingRowIndex = [Math]::Min($script:idx, $grid.Rows.Count - 1)
            $script:timer.Start()
        } else {
            $anyNG  = @($script:results | Where-Object { $_.Status -eq 'NG' }).Count -gt 0
            $anyMan = @($script:results | Where-Object { $_.Status -eq 'MANUAL' }).Count -gt 0
            if ($anyNG) {
                $banner.Text = "NG　要確認（赤の項目があります）"
                $banner.BackColor = [System.Drawing.Color]::FromArgb(211, 47, 47); $banner.ForeColor = [System.Drawing.Color]::White
            } elseif ($anyMan) {
                $banner.Text = "自動項目OK ／ 黄色(要目視)と物理項目を確認してください"
                $banner.BackColor = [System.Drawing.Color]::FromArgb(255, 193, 7); $banner.ForeColor = [System.Drawing.Color]::Black
            } else {
                $banner.Text = "OK　全項目 一致（物理項目は目視で）"
                $banner.BackColor = [System.Drawing.Color]::FromArgb(56, 142, 60); $banner.ForeColor = [System.Drawing.Color]::White
            }
            $form.AcceptButton = $btn
            try { $script:timer.Dispose() } catch {}
            Log 'collect: done'
        }
    })
    $form.Add_Shown({ if ($global:officeOn) { try { & $launchOffice } catch {} }; $script:timer.Start() })

    [void]$form.ShowDialog()
}
catch {
    Log ("MAIN EX: " + $_.Exception.Message + " | " + $_.ScriptStackTrace)
    try { [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "エラー") | Out-Null } catch {}
}
