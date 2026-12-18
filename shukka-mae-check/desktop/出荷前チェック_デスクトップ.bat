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
 出荷前チェック（デスクトップ用）
 - 案件設定を GitHub から取得（USBにローカルキャッシュ／オフライン時は前回値）
 - 白(一致)/赤(不一致) の照合項目と、緑(合格)/赤(NG) の条件項目を混在表示
#>

function Log([string]$m) {
    try { Add-Content -LiteralPath $global:LogPath -Value ((Get-Date -Format 'HH:mm:ss.fff') + ' ' + $m) -Encoding UTF8 } catch {}
}
Log 'desk: start'

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
try { Add-Type -AssemblyName Microsoft.VisualBasic } catch {}
try { [System.Windows.Forms.Application]::EnableVisualStyles() } catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

# 保存先（batと同じ場所）
$global:baseDir = $env:SELFDIR
if (-not $global:baseDir) { $global:baseDir = (Get-Location).Path }
if (-not $global:baseDir) { $global:baseDir = $PSScriptRoot }
if ($global:baseDir) { $global:baseDir = $global:baseDir.TrimEnd('\') }
$global:cacheDir = Join-Path $global:baseDir '設定キャッシュ'
try { if (-not (Test-Path $global:cacheDir)) { New-Item -ItemType Directory -Path $global:cacheDir -Force | Out-Null } } catch { $global:cacheDir = $global:baseDir }

# ===== GitHub設定（_github.json：owner/repo/branch/path。tokenは本体では不要） =====
$global:gh = @{ owner='daisuke0708'; repo='pc-cases'; branch='main'; path='cases' }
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
    # 案件一覧：まず _index.json を raw(CDN=レート制限なし) から。だめならAPI。＋キャッシュのファイル名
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
    try {
        $names += (Get-ChildItem -LiteralPath $global:cacheDir -Filter '*.json' -File -ErrorAction SilentlyContinue | ForEach-Object { $_.BaseName })
    } catch {}
    return @($names | Where-Object { $_ -and $_ -ne '_index' } | Select-Object -Unique | Sort-Object)
}

function Get-CaseConfig([string]$name) {
    # GitHub raw から取得→キャッシュ保存。失敗ならキャッシュから読む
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
    if ($text) {
        try { $text | Out-File -LiteralPath $cacheFile -Encoding UTF8 } catch {}
    } elseif (Test-Path $cacheFile) {
        try { $text = Get-Content -LiteralPath $cacheFile -Raw -Encoding UTF8; $src = 'cache' } catch {}
    }
    if (-not $text) { return $null }
    try {
        $cfg = $text | ConvertFrom-Json
        Add-Member -InputObject $cfg -NotePropertyName '_src' -NotePropertyValue $src -Force
        return $cfg
    } catch { Log ('case json parse fail: ' + $_.Exception.Message); return $null }
}

# ====== CrystalDiskInfo 連携（健康度・使用時間をSMARTから確実に取得） ======
function Find-CdiExe {
    $names = @('DiskInfoX64.exe','DiskInfo64.exe','DiskInfoA.exe','DiskInfoC.exe','DiskInfo.exe')
    # 1) 既知の固定パスを優先（速い）
    $dirs = @(
        (Join-Path $global:baseDir 'support\CrystalDiskInfo'),
        (Join-Path $global:baseDir 'CrystalDiskInfo'),
        $global:baseDir,
        (Join-Path ${env:ProgramFiles} 'CrystalDiskInfo'),
        (Join-Path ${env:ProgramFiles(x86)} 'CrystalDiskInfo')
    )
    foreach ($d in $dirs) {
        if (-not $d) { continue }
        foreach ($n in $names) { $p = Join-Path $d $n; if (Test-Path $p) { return $p } }
    }
    # 2) 見つからなければ、フォルダ名を問わずサブフォルダを再帰検索（support\ と baseDir 直下、深さ3まで）
    $roots = @((Join-Path $global:baseDir 'support'), $global:baseDir)
    foreach ($n in $names) {
        foreach ($r in $roots) {
            if (-not (Test-Path $r)) { continue }
            try {
                $hit = Get-ChildItem -LiteralPath $r -Filter $n -File -Recurse -Depth 3 -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($hit) { return $hit.FullName }
            } catch {}
        }
    }
    return $null
}

function Parse-CdiBlock([string]$model, $blk) {
    $health=$null; $hours=$null; $sizeGb=$null; $type=$null
    foreach ($ln in $blk) {
        if ($ln -match '(?i)(?:Health\s*Status|健康状態).*?\(\s*(\d+)\s*%\s*\)') { $health=[int]$matches[1] }
        elseif ($ln -match '(?i)(?:Power\s*On\s*Hours|使用時間)\s*:\s*([\d,]+)') { $hours=[int]($matches[1] -replace ',','') }
        elseif ($ln -match '(?i)(?:Disk\s*Size|ディスク\s*サイズ)\s*:\s*([\d.]+)\s*(GB|TB)') { $v=[double]$matches[1]; if($matches[2] -match '(?i)TB'){$v=$v*1000}; $sizeGb=[int][math]::Round($v) }
        elseif ($ln -match '(?i)(?:Rotation\s*Rate|回転数)\s*:\s*(.+)$') { $rr=$matches[1]; if($rr -match 'SSD'){$type='SSD'} elseif($rr -match '\d'){$type='HDD'} }
    }
    return [pscustomobject]@{ Model=$model; HealthPct=$health; Hours=$hours; SizeGB=$sizeGb; Type=$type }
}

function Get-CdiData {
    if ($global:cdiDone) { return $global:cdiData }
    $global:cdiDone = $true
    $global:cdiData = @()
    $exe = Find-CdiExe
    if (-not $exe) { Log 'cdi: exe not found'; return $global:cdiData }
    $dir = Split-Path $exe -Parent
    $txt = Join-Path $dir 'DiskInfo.txt'
    try { Remove-Item -LiteralPath $txt -ErrorAction SilentlyContinue } catch {}
    try {
        $p = Start-Process -FilePath $exe -ArgumentList '/CopyExit' -WorkingDirectory $dir -WindowStyle Hidden -PassThru
        if (-not $p.WaitForExit(25000)) { try { $p.Kill() } catch {}; Log 'cdi: timeout'; return $global:cdiData }
    } catch { Log ('cdi run fail: ' + $_.Exception.Message); return $global:cdiData }
    if (-not (Test-Path $txt)) { Log 'cdi: DiskInfo.txt not found'; return $global:cdiData }
    $content = $null
    try {
        $bytes = [System.IO.File]::ReadAllBytes($txt)
        try { $u = New-Object System.Text.UTF8Encoding($false,$true); $content = $u.GetString($bytes) }
        catch { $content = [System.Text.Encoding]::GetEncoding(932).GetString($bytes) }
    } catch { Log ('cdi read fail: ' + $_.Exception.Message); return $global:cdiData }
    if (-not $content) { return $global:cdiData }
    $lines = $content -split "`r`n|`n|`r"
    $disks = @()
    for ($i=0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^\s*-{10,}\s*$' -and ($i+2) -lt $lines.Count -and $lines[$i+1] -match '^\s*\(\s*\d+\s*\)\s+(.+?)\s*$' -and $lines[$i+2] -match '^\s*-{10,}\s*$') {
            $model = ($lines[$i+1] -replace '^\s*\(\s*\d+\s*\)\s+','').Trim()
            $j = $i+3; $blk=@()
            while ($j -lt $lines.Count -and $lines[$j] -notmatch '^\s*-{10,}\s*$') { $blk += $lines[$j]; $j++ }
            $disks += (Parse-CdiBlock $model $blk)
            $i = $j-1
        }
    }
    $global:cdiData = @($disks)
    Log ('cdi: parsed ' + $global:cdiData.Count + ' disks')
    return $global:cdiData
}

# ====== 物理ディスク情報（WMI）＋CDIオーバーレイ。一度だけ取得してキャッシュ ======
function Get-DiskData {
    if ($null -ne $global:diskData) { return $global:diskData }
    $res = Invoke-WithTimeout {
        $list = @()
        try {
            $pds = Get-PhysicalDisk -ErrorAction Stop | Where-Object { [string]$_.BusType -ne 'USB' }
            foreach ($pd in $pds) {
                $hours = $null; $wear = $null
                try { $rc = $pd | Get-StorageReliabilityCounter -ErrorAction Stop; $hours = $rc.PowerOnHours; $wear = $rc.Wear } catch {}
                $list += [pscustomobject]@{
                    Size  = [math]::Round([double]$pd.Size / 1e9)
                    Media = [string]$pd.MediaType
                    Hours = $hours
                    Wear  = $wear
                    Model = [string]$pd.FriendlyName
                    Bus   = [string]$pd.BusType
                    HealthPct = $null
                    CdiHours  = $null
                }
            }
        } catch {}
        ,$list
    } 25
    if ($null -eq $res) { $res = @() }
    $list = @($res)
    try {
        $cdi = Get-CdiData
        if ($cdi -and $cdi.Count -gt 0) {
            foreach ($d in $list) {
                $nm = ([string]$d.Model -replace '\s','').ToLower()
                $match = $null
                if ($nm) { $match = $cdi | Where-Object { (([string]$_.Model -replace '\s','').ToLower()) -eq $nm } | Select-Object -First 1 }
                if (-not $match -and $d.Size) {
                    $cand = @($cdi | Where-Object { $_.SizeGB -and ([math]::Abs([int]$_.SizeGB - [int]$d.Size) -le 40) })
                    if ($cand.Count -eq 1) { $match = $cand[0] }
                }
                if ($match) {
                    if ($null -ne $match.HealthPct) { $d.HealthPct = [int]$match.HealthPct }
                    if ($null -ne $match.Hours)     { $d.CdiHours  = [int]$match.Hours }
                }
            }
        }
    } catch { Log ('cdi overlay fail: ' + $_.Exception.Message) }
    $global:diskData = $list
    return $global:diskData
}

function Pick-Disk([string]$kind) {
    # kind: 'SSD' または 'HDD'
    $all = Get-DiskData
    $m = @($all | Where-Object { $_.Media -eq $kind })
    if ($m.Count -eq 0 -and $kind -eq 'SSD') {
        # MediaType未判定だがHDDでないものをSSD扱い
        $m = @($all | Where-Object { $_.Media -ne 'HDD' })
    }
    return ($m | Sort-Object Size -Descending | Select-Object -First 1)
}

function Judge-DiskCond($disk) {
    # 使用時間1万h以下 かつ 健康75%以上 → GREEN。CDI優先、取れない健康度は MANUAL
    if (-not $disk) { return @{ Detected='ディスク未検出'; Status='NG' } }
    $hours = $(if ($null -ne $disk.CdiHours) { [int]$disk.CdiHours } elseif ($null -ne $disk.Hours) { [int]$disk.Hours } else { $null })
    $srcH  = $(if ($null -ne $disk.CdiHours) { 'CDI' } elseif ($null -ne $disk.Hours) { 'WMI' } else { '' })
    $health = $null; $srcHe = ''
    if ($null -ne $disk.HealthPct) { $health = [int]$disk.HealthPct; $srcHe = 'CDI' }
    elseif ($null -ne $disk.Wear)  { $health = 100 - [int]$disk.Wear; $srcHe = 'WMI' }
    $parts = @()
    $hoursOk = $true; $healthOk = $true; $healthKnown = $true
    if ($null -ne $hours) { $parts += ("使用 $hours 時間" + $(if($srcH){" ($srcH)"}else{''})); $hoursOk = ($hours -le 10000) }
    else { $parts += '使用時間取得不可'; $hoursOk = $false; $healthKnown = $false }
    if ($null -ne $health) { $parts += ("健康度 $health%" + $(if($srcHe){" ($srcHe)"}else{''})); $healthOk = ($health -ge 75) }
    else { $parts += '健康度取得不可'; $healthKnown = $false }
    $detected = ($disk.Media + ' ' + $disk.Size + 'GB ／ ' + ($parts -join ' ／ '))
    if (-not $healthKnown) { return @{ Detected = $detected + '（要目視）'; Status='MANUAL' } }
    if ($hoursOk -and $healthOk) { return @{ Detected=$detected; Status='GREEN' } }
    return @{ Detected=$detected; Status='NG' }
}

function Test-Tokens([string]$expected, [string]$actual) {
    if (-not $actual) { return $false }
    $tokens = $expected -split '[\s　]+' | Where-Object { $_ }
    $a = $actual.ToLower()
    foreach ($t in $tokens) { if ($a.IndexOf($t.ToLower()) -lt 0) { return $false } }
    return $true
}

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

function Get-CpuGen([string]$num) {
    $len = $num.Length
    if ($len -eq 5) { return [int]$num.Substring(0, 2) }
    elseif ($len -eq 4) { if ($num.Substring(0,1) -eq '1') { return [int]$num.Substring(0,2) } else { return [int]$num.Substring(0,1) } }
    elseif ($len -eq 3) { return [int]$num.Substring(0,1) }
    return 0
}
function Test-CpuMatch([string]$expected, [string]$name) {
    if (-not $expected) { return $true }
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
    $model = [regex]::Match($expected, 'i[3579]-?\s*([0-9]{3,5}[A-Za-z0-9]*)')
    if ($model.Success) { if ($name.ToLower().IndexOf($model.Groups[1].Value.ToLower()) -lt 0) { $ok = $false } }
    if (-not $fam.Success -and -not $genWant.Success -and -not $model.Success) { $ok = (Test-Tokens $expected $name) }
    return $ok
}

function Get-Detection($item) {
    $type = $item.Type
    $expected = $item.Expected
    try {
        switch ($type) {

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
                $r = Judge-Model $expected $maker $cand 'GREEN'
                return @{ Detected = ($shownFull + $r.Note); Status = $r.Status }
            }

            'CPU' {
                $name = (Get-CimInstance Win32_Processor -OperationTimeoutSec 8 -ErrorAction Stop | Select-Object -First 1).Name
                if (-not $expected) { return @{ Detected = "$name"; Status = 'WHITE' } }
                $ok = Test-CpuMatch $expected $name
                return @{ Detected = $name; Status = $(if ($ok) {'WHITE'} else {'NG'}) }
            }

            'Memory' {
                $bytes = (Get-CimInstance Win32_PhysicalMemory -OperationTimeoutSec 8 -ErrorAction Stop | Measure-Object -Property Capacity -Sum).Sum
                $gb = [math]::Round($bytes / 1GB)
                if (-not $expected) { return @{ Detected = "$gb GB"; Status = 'WHITE' } }
                $want = [regex]::Match([string]$expected, '(\d+)')
                if (-not $want.Success) { return @{ Detected = "$gb GB"; Status = 'MANUAL' } }
                $w = [int]$want.Value
                $ok = if ([string]$expected -match '以上') { $gb -ge $w } else { $gb -eq $w }
                return @{ Detected = "$gb GB"; Status = $(if ($ok) {'WHITE'} else {'NG'}) }
            }

            'SSDSize' {
                $d = Pick-Disk 'SSD'
                if (-not $d) { return @{ Detected = 'SSD未検出'; Status = 'NG' } }
                $detected = "$($d.Media) $($d.Size) GB"
                if (-not $expected) { return @{ Detected = $detected; Status = 'WHITE' } }
                $want = [int]([regex]::Match([string]$expected, '(\d+)').Value)
                $sizeOk = if ([string]$expected -match '以上') { $d.Size -ge $want } else { ([math]::Abs($d.Size - $want) -le [math]::Max(8, $want * 0.07)) }
                $ok = ($want -gt 0) -and $sizeOk
                if ($d.Media -eq 'HDD') { $ok = $false }
                return @{ Detected = $detected; Status = $(if ($ok) {'WHITE'} else {'NG'}) }
            }

            'SSDCond'  { return (Judge-DiskCond (Pick-Disk 'SSD')) }

            'HDDSize' {
                $d = Pick-Disk 'HDD'
                if (-not $d) { return @{ Detected = 'HDD未検出'; Status = 'NG' } }
                $detected = "$($d.Media) $($d.Size) GB"
                if (-not $expected) { return @{ Detected = $detected; Status = 'WHITE' } }
                $want = [int]([regex]::Match([string]$expected, '(\d+)').Value)
                $sizeOk = if ([string]$expected -match '以上') { $d.Size -ge $want } else { ([math]::Abs($d.Size - $want) -le [math]::Max(16, $want * 0.07)) }
                $ok = ($want -gt 0) -and $sizeOk
                return @{ Detected = $detected; Status = $(if ($ok) {'WHITE'} else {'NG'}) }
            }

            'HDDCond'  { return (Judge-DiskCond (Pick-Disk 'HDD')) }

            'GPU' {
                $vcs = Get-CimInstance Win32_VideoController -OperationTimeoutSec 8 -ErrorAction Stop
                $real = $vcs | Where-Object { $_.Name -and ($_.Name -notmatch 'Basic Display|Basic Render|標準 VGA|Standard VGA|Remote Display|RDP|Mirror|DameWare') }
                if ($real) {
                    $names = (@($real | ForEach-Object { $_.Name }) -join '、')
                    return @{ Detected = "GPU認識: $names"; Status = 'GREEN' }
                }
                return @{ Detected = 'GPU未認識（基本ディスプレイのみ）'; Status = 'NG' }
            }

            'DeviceManager' {
                $bad = Get-CimInstance Win32_PnPEntity -OperationTimeoutSec 8 -ErrorAction Stop | Where-Object {
                    $_.ConfigManagerErrorCode -ne $null -and [int]$_.ConfigManagerErrorCode -ne 0 -and [int]$_.ConfigManagerErrorCode -ne 22
                }
                $n = @($bad).Count
                if ($n -eq 0) { return @{ Detected = '注意マークなし（デバイス正常）'; Status = 'GREEN' } }
                $names = (@($bad) | Select-Object -First 3 | ForEach-Object { $_.Name }) -join '、'
                return @{ Detected = "注意あり ${n}件: $names"; Status = 'NG' }
            }

            'OS' {
                $os = Get-CimInstance Win32_OperatingSystem -OperationTimeoutSec 8 -ErrorAction Stop
                $disp = ''
                try { $disp = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -Name DisplayVersion -ErrorAction Stop).DisplayVersion } catch {}
                $detected = "$($os.Caption) / $($os.OSArchitecture)" + $(if ($disp) { " / $disp" } else { "" })
                if (-not $expected) { return @{ Detected = $detected; Status = 'WHITE' } }
                $ok = $true
                foreach ($k in '11','10') {   # エディション(Pro/Home)は判定に入れない
                    if (([string]$expected -match $k) -and ($os.Caption -notmatch $k)) { $ok = $false }
                }
                if     ([string]$expected -match '64' -and $os.OSArchitecture -notmatch '64') { $ok = $false }
                elseif ([string]$expected -match '32' -and $os.OSArchitecture -notmatch '32') { $ok = $false }
                $vm = [regex]::Match([string]$expected, '(\d\d)H(\d)')
                if ($vm.Success -and $disp) {
                    $am = [regex]::Match($disp, '(\d\d)H(\d)')
                    if ($am.Success) {
                        $need = [int]$vm.Groups[1].Value * 10 + [int]$vm.Groups[2].Value
                        $actv = [int]$am.Groups[1].Value * 10 + [int]$am.Groups[2].Value
                        if     ([string]$expected -match '以上') { if ($actv -lt $need) { $ok = $false } }
                        elseif ([string]$expected -match '以下') { if ($actv -gt $need) { $ok = $false } }
                        else                                     { if ($actv -ne $need) { $ok = $false } }
                    }
                }
                return @{ Detected = $detected; Status = $(if ($ok) {'WHITE'} else {'NG'}) }
            }

            'DVD' {
                $cds = Get-CimInstance Win32_CDROMDrive -OperationTimeoutSec 8 -ErrorAction SilentlyContinue
                if (-not $cds) { return @{ Detected = '光学ドライブなし'; Status = 'GREEN' } }
                $loaded = @($cds | Where-Object { $_.MediaLoaded -eq $true })
                if ($loaded.Count -gt 0) {
                    return @{ Detected = "ディスクが入っています（$($loaded[0].Drive)）→ 取り出してください"; Status = 'NG' }
                }
                return @{ Detected = 'ディスクなし（空）'; Status = 'GREEN' }
            }

            'PKDesktop' {
                $kw = if ($expected) { [string]$expected } else { 'プロダクトキー|product ?key|ライセンス|license|PK' }
                $roots = @()
                foreach ($b in @($env:USERPROFILE, $env:PUBLIC)) {
                    if ($b) { $p = Join-Path $b 'Desktop'; if (Test-Path $p) { $roots += $p } }
                }
                $hit = @()
                foreach ($rt in $roots) {
                    try { $hit += (Get-ChildItem -LiteralPath $rt -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -match $kw }) } catch {}
                }
                $hit = @($hit)
                if ($hit.Count -gt 0) {
                    $sample = (@($hit | Select-Object -First 3 | ForEach-Object { $_.Name }) -join '、')
                    return @{ Detected = "デスクトップにPKあり: $sample"; Status = 'GREEN' }
                }
                return @{ Detected = "デスクトップにPK（$kw）が見つかりません"; Status = 'NG' }
            }

            'OfficeActivate' {
                # Word を一律で自動起動（認証は目視・総合判定には含めない）
                return @{ Detected = 'Word自動起動（認証は目視・総合判定には含めません）'; Status = 'INFO' }
            }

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
        'WHITE'   { $bg = [System.Drawing.Color]::FromArgb(200, 230, 201);      $fg = [System.Drawing.Color]::FromArgb(20, 90, 30) }
        'GREEN'   { $bg = [System.Drawing.Color]::FromArgb(200, 230, 201);      $fg = [System.Drawing.Color]::FromArgb(20, 90, 30) }
        'NG'      { $bg = [System.Drawing.Color]::FromArgb(255, 205, 210);      $fg = [System.Drawing.Color]::FromArgb(150, 20, 20) }
        'MANUAL'  { $bg = [System.Drawing.Color]::FromArgb(255, 236, 179);      $fg = [System.Drawing.Color]::FromArgb(120, 80, 0) }
        'INFO'    { $bg = [System.Drawing.Color]::White;                        $fg = [System.Drawing.Color]::FromArgb(40, 40, 40) }
        'PENDING' { $bg = [System.Drawing.Color]::FromArgb(238, 238, 238);      $fg = [System.Drawing.Color]::FromArgb(120, 120, 120) }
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
    if ($cfg.model) { $spec += @{ Key='筐体名(型名/品名)'; Expected=[string]$cfg.model; Type='Model' } }
    $spec += @{ Key='CPU';                 Expected=[string]$cfg.cpu;    Type='CPU' }
    $memExp = ''; if ($cfg.memory) { $memExp = "$([string]$cfg.memory) GB" } elseif ($cfg.memoryGB) { $memExp = "$([int]$cfg.memoryGB) GB" }
    $spec += @{ Key='メモリ';              Expected=$memExp;             Type='Memory' }
    $ssdExp = ''; if ($cfg.ssd) { $ssdExp = [string]$cfg.ssd } elseif ($cfg.ssdGB) { $ssdExp = [string][int]$cfg.ssdGB }
    $ssd = 0; [void][int]::TryParse(([regex]::Match($ssdExp,'(\d+)').Value), [ref]$ssd)
    $hdd = 0; if ($cfg.hddGB) { $hdd = [int]$cfg.hddGB }
    if ($ssd -gt 0) {
        $spec += @{ Key='SSD容量';         Expected="$ssdExp GB";       Type='SSDSize' }
        $spec += @{ Key='SSD使用時間/健康'; Expected='1万h以下かつ75%以上'; Type='SSDCond' }
    }
    if ($hdd -gt 0) {
        $spec += @{ Key='HDD容量';         Expected="$hdd GB";          Type='HDDSize' }
        $spec += @{ Key='HDD使用時間/健康'; Expected='1万h以下かつ75%以上'; Type='HDDCond' }
    }
    if (Truthy $cfg.gpu $true) { $spec += @{ Key='GPU認識'; Expected='認識していること'; Type='GPU' } }
    $spec += @{ Key='デバイス状態(デバマネ)'; Expected='注意マークなし'; Type='DeviceManager' }
    $spec += @{ Key='OSバージョン';        Expected=[string]$cfg.os;     Type='OS' }
    $spec += @{ Key='DVD残り';             Expected='ディスクが残っていないこと'; Type='DVD' }
    $officeOn = Truthy $cfg.office $false
    if ($officeOn) {
        $spec += @{ Key='PKがデスクトップにある'; Expected=[string]$cfg.pkKeyword; Type='PKDesktop' }
        # Office は案件で「あり」のときだけWord起動（白文字・総合判定には含めない）
        $spec += @{ Key='Office（起動のみ）'; Expected='Word自動起動'; Type='OfficeActivate' }
    }
    return ,$spec
}

# ================= 案件選択ダイアログ =================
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
    $f.Text = '案件を選択'; $f.StartPosition = 'CenterScreen'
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
    $g = $global:gh
    $info.Text = "リポジトリ: $($g.owner)/$($g.repo)  ($($g.branch)/$($g.path))"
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
    if (-not $caseName) { Log 'desk: cancelled at case select'; return }

    $cfg = Get-CaseConfig $caseName
    if (-not $cfg) {
        [System.Windows.Forms.MessageBox]::Show("案件『$caseName』の設定を取得できませんでした。`nネット接続とGitHub設定(_github.json)、案件名をご確認ください。","取得エラー",'OK','Error') | Out-Null
        return
    }
    $srcLabel = if ($cfg._src -eq 'github') { 'GitHubから取得' } elseif ($cfg._src -eq 'cache') { 'キャッシュ（前回値）' } else { '' }
    $Spec = Build-Spec $cfg
    $officeOn = ($Spec | Where-Object { $_.Type -eq 'OfficeActivate' }).Count -gt 0

    $form = New-Object System.Windows.Forms.Form
    $form.Text = "出荷前チェック（デスクトップ） - $caseName"
    $form.StartPosition = 'CenterScreen'
    $form.Size = New-Object System.Drawing.Size(960, 820)
    $form.WindowState = [System.Windows.Forms.FormWindowState]::Maximized
    $form.BackColor = [System.Drawing.Color]::White
    $form.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
    $form.TopMost = $true
    $form.Add_Shown({ $form.Activate() })

    # Word 自動起動（Officeあり案件のみ）。約9秒だけ前面を譲る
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
            $t = New-Object System.Windows.Forms.Timer
            $t.Interval = 9000
            $t.Add_Tick({ try { $form.TopMost = $true; $form.Activate() } catch {}; $this.Stop(); $this.Dispose() })
            $t.Start()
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
    $grid.Columns[0].FillWeight = 54; $grid.Columns[1].FillWeight = 60
    $grid.Columns[2].FillWeight = 116; $grid.Columns[3].FillWeight = 36
    $root.Controls.Add($grid, 0, 1)

    foreach ($item in $Spec) {
        $idx = $grid.Rows.Add($item.Key, $item.Expected, '確認中…', '…')
        Set-RowColor $grid.Rows[$idx] 'PENDING'
        $grid.Rows[$idx].DefaultCellStyle.Font = New-Object System.Drawing.Font('Yu Gothic UI', 12, [System.Drawing.FontStyle]::Bold)
        $grid.Rows[$idx].Height = 40
    }

    $note = New-Object System.Windows.Forms.Label
    $note.Dock = 'Fill'; $note.AutoSize = $false; $note.Height = 150
    $note.Padding = New-Object System.Windows.Forms.Padding(12, 8, 12, 8)
    $note.Font = New-Object System.Drawing.Font('Yu Gothic UI', 10)
    $note.ForeColor = [System.Drawing.Color]::FromArgb(70, 70, 70)
    $deliv = ''
    if ($cfg.delivery)  { $deliv += "納品先: $($cfg.delivery)　" }
    if ($cfg.contents)  { $deliv += "納品内容: $($cfg.contents)" }
    $note.Text = @"
【照合】CPU・メモリ・SSD/HDD容量・OSは指定値と照合し、一致=緑／不一致=赤。
【緑赤】SSD/HDD使用時間(1万h以下)かつ健康度(75%以上)・GPU認識・デバマネ注意マーク・DVD残り は 合格=緑／NG=赤。健康度/使用時間が取れない場合は黄色(要目視)。
【DVD】光学ドライブにディスクが入っていると赤（取り出してください）。ドライブ無し/空は緑。
$(if($officeOn){'【Office】Wordを自動起動します（認証は目視）。PKファイルがデスクトップにあれば緑。'})
【物理確認（ツール対象外）】ケースのネジ締め・ACの数/種類・付属品・$deliv は目視で確認してください。
"@
    $root.Controls.Add($note, 0, 2)

    $panel = New-Object System.Windows.Forms.Panel; $panel.Dock = 'Fill'
    $btn = New-Object System.Windows.Forms.Button
    $btn.Text = '閉じる (Esc)'; $btn.Width = 170; $btn.Height = 40; $btn.Dock = 'Right'
    $btn.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
    $btn.Add_Click({ $form.Close() })
    $panel.Controls.Add($btn); $root.Controls.Add($panel, 0, 3)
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
            $judge = switch ($d.Status) { 'WHITE' {'○ 一致'} 'GREEN' {'○ 合格'} 'NG' {'× NG'} 'MANUAL' {'要 目視'} 'INFO' {'Word起動'} default { $d.Status } }
            $row.Cells[3].Value = $judge
            Set-RowColor $row $d.Status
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
                $banner.Text = "OK　全項目クリア（物理項目は目視で）"
                $banner.BackColor = [System.Drawing.Color]::FromArgb(56, 142, 60); $banner.ForeColor = [System.Drawing.Color]::White
            }
            $form.AcceptButton = $btn
            try { $script:timer.Dispose() } catch {}
            Log 'collect: done'
        }
    })
    $form.Add_Shown({ if ($officeOn) { try { & $launchOffice } catch {} }; $script:timer.Start() })

    [void]$form.ShowDialog()
}
catch {
    Log ("MAIN EX: " + $_.Exception.Message + " | " + $_.ScriptStackTrace)
    try { [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "エラー") | Out-Null } catch {}
}
