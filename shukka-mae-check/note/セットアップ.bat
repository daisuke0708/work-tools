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
 セットアップ（案件登録）ツール
 - GitHub設定(owner/repo/branch/path/token)を保存
 - 案件ごとの期待値を入力し JSON化、GitHub Contents API でトークン送信
 - 入力欄はプルダウン(入力＋検索可)。案件名はカレンダー日付付き
#>

function Log([string]$m) {
    try { Add-Content -LiteralPath $global:LogPath -Value ((Get-Date -Format 'HH:mm:ss.fff') + ' ' + $m) -Encoding UTF8 } catch {}
}
Log 'setup: start'

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
try { [System.Windows.Forms.Application]::EnableVisualStyles() } catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

$global:baseDir = $env:SELFDIR
if (-not $global:baseDir) { $global:baseDir = (Get-Location).Path }
if (-not $global:baseDir) { $global:baseDir = $PSScriptRoot }
if ($global:baseDir) { $global:baseDir = $global:baseDir.TrimEnd('\') }

# 設定・部品ファイルは「データ」サブフォルダにまとめる（表はセットアップ.batだけ）
$global:dataDir = Join-Path $global:baseDir 'データ'
try { if (-not (Test-Path $global:dataDir)) { New-Item -ItemType Directory -Path $global:dataDir -Force | Out-Null } } catch { $global:dataDir = $global:baseDir }

# 旧配置（baseDir直下）に置かれていた設定・部品を一度だけデータへ移動（再入力不要にする）
foreach ($fn in '_github_admin.json','_kintone.json','_github.json','_last_case.txt','kin_cli.py','spec_parser.py') {
    try {
        $old = Join-Path $global:baseDir $fn
        $new = Join-Path $global:dataDir $fn
        if ((Test-Path $old) -and -not (Test-Path $new)) { Move-Item -LiteralPath $old -Destination $new -Force -ErrorAction SilentlyContinue }
    } catch {}
}
foreach ($dn in '設定キャッシュ','__pycache__') {
    try {
        $oldD = Join-Path $global:baseDir $dn
        $newD = Join-Path $global:dataDir $dn
        if ((Test-Path $oldD) -and -not (Test-Path $newD)) { Move-Item -LiteralPath $oldD -Destination $newD -Force -ErrorAction SilentlyContinue }
    } catch {}
}

# ログもデータへ
try { $global:LogPath = Join-Path $global:dataDir 'debug_log.txt' } catch {}

$global:cacheDir = Join-Path $global:dataDir '設定キャッシュ'
try { if (-not (Test-Path $global:cacheDir)) { New-Item -ItemType Directory -Path $global:cacheDir -Force | Out-Null } } catch {}

$ghFull = @{ owner=''; repo=''; branch='main'; path='cases'; token='' }
$global:ghPath = Join-Path $global:dataDir '_github_admin.json'
if (Test-Path $global:ghPath) {
    try {
        $j = Get-Content -LiteralPath $global:ghPath -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($k in 'owner','repo','branch','path','token') { if ($null -ne $j.$k) { $ghFull[$k] = [string]$j.$k } }
    } catch {}
}

# ===== 候補リスト =====
$cpuItems = @('Core i3','Core i5','Core i7','Core i9')
foreach ($fam in 'Core i3','Core i5','Core i7') { foreach ($g in 6..14) { $cpuItems += "$fam 第${g}世代" } }
foreach ($g in 8..14) { $cpuItems += "Core i9 第${g}世代" }
$cpuItems += @('Celeron','Pentium','Core 5','Core 7','Ryzen 3','Ryzen 5','Ryzen 7')
$memItems = @('4','8','16','32','64')
$ssdItems = @('0','128','256','512','1024','2048')
$osItems  = @(
    'Windows 11 Pro 64bit','Windows 11 Home 64bit',
    'Windows 11 Pro 64bit 22H2','Windows 11 Pro 64bit 23H2','Windows 11 Pro 64bit 24H2','Windows 11 Pro 64bit 25H2','Windows 11 Pro 64bit 26H2',
    'Windows 11 Home 64bit 24H2','Windows 11 Home 64bit 25H2','Windows 11 Home 64bit 26H2',
    'Windows 10 Pro 64bit','Windows 10 Home 64bit','Windows 10 Pro 64bit 22H2'
)
$makerItems = @('東芝','dynabook','富士通','FMV','NEC','HP','Lenovo','ThinkPad','DELL','ASUS','Acer','Panasonic','Let''s note','Microsoft','Surface','VAIO','mouse','EPSON')
$screenItems = @('10.1','11.6','12.5','13.3','14.0','15.6','16.0','17.3')
$resItems = @('HD','FHD','HD・FHD(混在)','FHD・HD','HD+','WUXGA','QHD','4K')
$modelItems = @('')

function New-Label($text,$x,$y,$w) {
    $l = New-Object System.Windows.Forms.Label
    $l.Text = $text; $l.SetBounds($x,$y,$w,24); $l.Font = New-Object System.Drawing.Font('Yu Gothic UI',10)
    return $l
}
function New-Text($x,$y,$w,$val) {
    $t = New-Object System.Windows.Forms.TextBox
    $t.SetBounds($x,$y,$w,26); $t.Font = New-Object System.Drawing.Font('Yu Gothic UI',11)
    if ($val) { $t.Text = [string]$val }
    return $t
}
function New-Combo($x,$y,$w,$items,$val) {
    $c = New-Object System.Windows.Forms.ComboBox
    $c.SetBounds($x,$y,$w,26); $c.Font = New-Object System.Drawing.Font('Yu Gothic UI',11)
    $c.DropDownStyle = 'DropDown'
    $c.AutoCompleteMode = 'SuggestAppend'; $c.AutoCompleteSource = 'ListItems'
    foreach ($i in $items) { if ($i -ne '') { [void]$c.Items.Add($i) } }
    if ($val) { $c.Text = [string]$val }
    return $c
}

$global:form = New-Object System.Windows.Forms.Form
$global:form.Text = 'セットアップ（案件登録）'
$global:form.StartPosition = 'CenterScreen'
$global:form.Size = New-Object System.Drawing.Size(770, 960)
$global:form.BackColor = [System.Drawing.Color]::White
$global:form.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
$global:form.AutoScroll = $true

# ===== GitHub設定 =====
$gb = New-Object System.Windows.Forms.GroupBox
$gb.Text = 'GitHub設定（管理PCのみ・tokenはここだけに保存）'; $gb.SetBounds(16, 10, 722, 176)
$gb.Font = New-Object System.Drawing.Font('Yu Gothic UI', 10, [System.Drawing.FontStyle]::Bold)
$global:form.Controls.Add($gb)
$gb.Controls.Add((New-Label 'owner（ユーザー/組織）' 14 28 180))
$global:txtOwner = New-Text 200 26 240 $ghFull.owner; $gb.Controls.Add($global:txtOwner)
$gb.Controls.Add((New-Label 'repo（リポジトリ名）' 460 28 120))
$global:txtRepo = New-Text 590 26 120 $ghFull.repo; $gb.Controls.Add($global:txtRepo)
$gb.Controls.Add((New-Label 'branch' 14 64 180))
$global:txtBranch = New-Text 200 62 120 $ghFull.branch; $gb.Controls.Add($global:txtBranch)
$gb.Controls.Add((New-Label 'path（保存フォルダ）' 340 64 150))
$global:txtPath = New-Text 500 62 210 $ghFull.path; $gb.Controls.Add($global:txtPath)
$gb.Controls.Add((New-Label 'token（PAT）' 14 100 180))
$global:txtToken = New-Text 200 98 510 $ghFull.token; $global:txtToken.UseSystemPasswordChar = $true; $gb.Controls.Add($global:txtToken)
$global:chkShow = New-Object System.Windows.Forms.CheckBox
$global:chkShow.Text = 'token表示'; $global:chkShow.SetBounds(200, 130, 110, 24); $gb.Controls.Add($global:chkShow)
$global:chkShow.Add_CheckedChanged({ $global:txtToken.UseSystemPasswordChar = -not $global:chkShow.Checked })
$btnSaveGh = New-Object System.Windows.Forms.Button
$btnSaveGh.Text = 'GitHub設定を保存'; $btnSaveGh.SetBounds(330, 126, 160, 34); $gb.Controls.Add($btnSaveGh)
$btnDist = New-Object System.Windows.Forms.Button
$btnDist.Text = '配布用_github.jsonを出力'; $btnDist.SetBounds(500, 126, 210, 34); $gb.Controls.Add($btnDist)

# ===== 案件設定（kintoneの商品情報と同じ並び） =====
$cb = New-Object System.Windows.Forms.GroupBox
$cb.Text = '案件設定（kintoneの商品情報と同じ並び）'; $cb.SetBounds(16, 194, 722, 470)
$cb.Font = New-Object System.Drawing.Font('Yu Gothic UI', 10, [System.Drawing.FontStyle]::Bold)
$global:form.Controls.Add($cb)

# 案件名 行
$cb.Controls.Add((New-Label '案件名' 14 28 70))
$global:txtCase = New-Combo 86 26 240 @() ''
$cb.Controls.Add($global:txtCase)
$global:chkDate = New-Object System.Windows.Forms.CheckBox
$global:chkDate.Text = '日付を付ける'; $global:chkDate.SetBounds(332, 28, 100, 24); $global:chkDate.Checked = $true; $cb.Controls.Add($global:chkDate)
$btnKin = New-Object System.Windows.Forms.Button
$btnKin.Text = 'kintoneから取込'; $btnKin.SetBounds(436, 25, 120, 30)
$btnKin.BackColor = [System.Drawing.Color]::FromArgb(33,110,180); $btnKin.ForeColor = [System.Drawing.Color]::White
$cb.Controls.Add($btnKin)
$btnLoad = New-Object System.Windows.Forms.Button
$btnLoad.Text = '既存を読込'; $btnLoad.SetBounds(562, 25, 150, 30); $cb.Controls.Add($btnLoad)

# 納期 行
$cb.Controls.Add((New-Label '納期' 14 64 70))
$global:dtp = New-Object System.Windows.Forms.DateTimePicker
$global:dtp.Format = 'Custom'; $global:dtp.CustomFormat = 'yyyy-MM-dd'; $global:dtp.ShowUpDown = $false
$global:dtp.SetBounds(86, 62, 150, 26); $global:dtp.Font = New-Object System.Drawing.Font('Yu Gothic UI',11); $cb.Controls.Add($global:dtp)
$global:lblFinal = New-Object System.Windows.Forms.Label
$global:lblFinal.SetBounds(246, 66, 352, 22); $global:lblFinal.ForeColor = [System.Drawing.Color]::FromArgb(20,110,40)
$global:lblFinal.Font = New-Object System.Drawing.Font('Yu Gothic UI',10,[System.Drawing.FontStyle]::Bold); $cb.Controls.Add($global:lblFinal)
$btnDel = New-Object System.Windows.Forms.Button
$btnDel.Text = 'この案件を削除'; $btnDel.SetBounds(604, 61, 108, 28)
$btnDel.BackColor = [System.Drawing.Color]::FromArgb(211,47,47); $btnDel.ForeColor = [System.Drawing.Color]::White
$cb.Controls.Add($btnDel)

# メーカー
$cb.Controls.Add((New-Label 'メーカー' 14 100 120))
$global:cmbMaker = New-Combo 140 98 572 $makerItems ''; $cb.Controls.Add($global:cmbMaker)

# 筐体名（機種）
$cb.Controls.Add((New-Label '筐体名（機種）' 14 136 120))
$global:cmbModel = New-Combo 140 134 572 $modelItems ''; $cb.Controls.Add($global:cmbModel)

# CPU
$cb.Controls.Add((New-Label 'CPU' 14 172 70))
$global:cmbCpu = New-Combo 86 170 480 $cpuItems 'Core i5 第8世代'; $cb.Controls.Add($global:cmbCpu)

# メモリ / SSD / HDD
$cb.Controls.Add((New-Label 'メモリ(GB)' 14 208 80))
$global:cmbMem = New-Combo 96 206 90 $memItems '8'; $cb.Controls.Add($global:cmbMem)
$cb.Controls.Add((New-Label 'SSD(GB)' 210 208 60))
$global:cmbSsd = New-Combo 272 206 90 $ssdItems '256'; $cb.Controls.Add($global:cmbSsd)
$global:chkSsdGte = New-Object System.Windows.Forms.CheckBox
$global:chkSsdGte.Text = '以上'; $global:chkSsdGte.SetBounds(368, 208, 56, 24); $cb.Controls.Add($global:chkSsdGte)
$cb.Controls.Add((New-Label 'HDD(GB)' 440 208 70))
$global:txtHdd = New-Text 512 206 70 '0'; $cb.Controls.Add($global:txtHdd)
$cb.Controls.Add((New-Label '※0=なし' 590 208 100))

# OS
$cb.Controls.Add((New-Label 'OS' 14 246 40))
$global:cmbOs = New-Combo 86 244 400 $osItems 'Windows 11 Pro 64bit'; $cb.Controls.Add($global:cmbOs)
$global:cmbOsOp = New-Combo 492 244 90 @('ちょうど','以上','以下') 'ちょうど'
$global:cmbOsOp.DropDownStyle = 'DropDownList'; $cb.Controls.Add($global:cmbOsOp)

# モニターサイズ / 解像度
$cb.Controls.Add((New-Label 'モニターサイズ(型)' 14 282 130))
$global:cmbScreen = New-Combo 150 280 90 $screenItems ''; $cb.Controls.Add($global:cmbScreen)
$cb.Controls.Add((New-Label '解像度' 260 282 50))
$global:cmbRes = New-Combo 312 280 254 $resItems ''; $cb.Controls.Add($global:cmbRes)

# カメラ / 無線WiFi / Bluetooth / 有線LAN / GPU
$global:chkCam = New-Object System.Windows.Forms.CheckBox
$global:chkCam.Text = 'カメラ'; $global:chkCam.SetBounds(14, 318, 76, 24); $global:chkCam.Checked = $true; $cb.Controls.Add($global:chkCam)
$global:chkWifi = New-Object System.Windows.Forms.CheckBox
$global:chkWifi.Text = '無線WiFi'; $global:chkWifi.SetBounds(96, 318, 96, 24); $global:chkWifi.Checked = $true; $cb.Controls.Add($global:chkWifi)
$global:chkBt = New-Object System.Windows.Forms.CheckBox
$global:chkBt.Text = 'Bluetooth'; $global:chkBt.SetBounds(198, 318, 104, 24); $cb.Controls.Add($global:chkBt)
$global:chkLan = New-Object System.Windows.Forms.CheckBox
$global:chkLan.Text = '有線LAN'; $global:chkLan.SetBounds(308, 318, 90, 24); $cb.Controls.Add($global:chkLan)
$global:chkGpu = New-Object System.Windows.Forms.CheckBox
$global:chkGpu.Text = 'GPU'; $global:chkGpu.SetBounds(404, 318, 70, 24); $global:chkGpu.Checked = $true; $cb.Controls.Add($global:chkGpu)

# Office / PK
$global:chkOffice = New-Object System.Windows.Forms.CheckBox
$global:chkOffice.Text = 'Officeあり（Word自動起動／デスクトップはPK確認）'; $global:chkOffice.SetBounds(14, 352, 400, 24); $cb.Controls.Add($global:chkOffice)
$cb.Controls.Add((New-Label 'PK検索語' 440 354 70))
$global:txtPk = New-Text 512 352 200 'プロダクトキー|product ?key|ライセンス|PK'; $cb.Controls.Add($global:txtPk)

# 充電下限 / 健康度下限
$cb.Controls.Add((New-Label '充電下限(%)' 14 390 90))
$global:txtChg = New-Text 110 388 60 '50'; $cb.Controls.Add($global:txtChg)
$cb.Controls.Add((New-Label 'バッテリー健康度下限(%)' 190 390 170))
$global:txtBh = New-Text 362 388 60 '40'; $cb.Controls.Add($global:txtBh)
$cb.Controls.Add((New-Label '※新品は100' 432 390 120))

# 備考
$cb.Controls.Add((New-Label '備考' 14 426 60))
$global:txtNote = New-Text 86 424 626 ''; $cb.Controls.Add($global:txtNote)

# ===== 保存ボタン =====
$btnPush = New-Object System.Windows.Forms.Button
$btnPush.Text = 'GitHubへ保存（送信）'; $btnPush.SetBounds(196, 680, 220, 34)
$btnPush.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11, [System.Drawing.FontStyle]::Bold)
$btnPush.BackColor = [System.Drawing.Color]::FromArgb(56,142,60); $btnPush.ForeColor = [System.Drawing.Color]::White
$global:form.Controls.Add($btnPush)
$btnLocal = New-Object System.Windows.Forms.Button
$btnLocal.Text = 'ローカルにも保存（動作確認用）'; $btnLocal.SetBounds(426, 680, 280, 34); $global:form.Controls.Add($btnLocal)

# ===== ステータス =====
$global:lblStatus = New-Object System.Windows.Forms.Label
$global:lblStatus.SetBounds(20, 724, 722, 80)
$global:lblStatus.Font = New-Object System.Drawing.Font('Yu Gothic UI', 11)
$global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(40,40,40)
$global:form.Controls.Add($global:lblStatus)

function Set-Status([string]$msg, [string]$kind='info') {
    switch ($kind) {
        'ok'   { $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(20,110,40) }
        'err'  { $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(150,20,20) }
        default { $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(40,40,120) }
    }
    $global:lblStatus.Text = $msg; $global:form.Refresh()
}

function Get-FinalCaseName {
    $base = $global:txtCase.Text.Trim()
    if ($global:chkDate.Checked) {
        $base = [regex]::Replace($base, '_\d{8}$', '')
        return ($base + '_' + $global:dtp.Value.ToString('yyyyMMdd'))
    }
    return $base
}
function Update-Final {
    $f = Get-FinalCaseName
    if ($f) { $global:lblFinal.Text = "→ 登録名: $f" } else { $global:lblFinal.Text = '' }
}

function Get-GhParams {
    return @{
        owner  = $global:txtOwner.Text.Trim()
        repo   = $global:txtRepo.Text.Trim()
        branch = $(if ($global:txtBranch.Text.Trim()) { $global:txtBranch.Text.Trim() } else { 'main' })
        path   = $(if ($global:txtPath.Text.Trim())   { $global:txtPath.Text.Trim().Trim('/') } else { 'cases' })
        token  = $global:txtToken.Text.Trim()
    }
}

# 保存/削除後に _index.json（案件名一覧）を更新。検査ツールはこれをraw(CDN)で読む＝APIレート制限を回避
function Update-CaseIndex {
    $g = Get-GhParams
    if (-not $g.owner -or -not $g.repo -or -not $g.token) { return }
    $h = @{ Authorization = "Bearer $($g.token)"; 'User-Agent'='pc-setup'; Accept='application/vnd.github+json' }
    $listUri = "https://api.github.com/repos/$($g.owner)/$($g.repo)/contents/$($g.path)?ref=$($g.branch)"
    $names = @()
    try {
        $r = Invoke-RestMethod -Uri $listUri -Headers $h -Method Get -TimeoutSec 20
        $names = @($r | Where-Object { $_.name -match '\.json$' -and $_.name -ne '_index.json' } | ForEach-Object { $_.name -replace '\.json$','' } | Sort-Object)
    } catch { Log ('index list fail: ' + $_.Exception.Message); return }
    $json = '[' + (($names | ForEach-Object { '"' + ($_ -replace '\\','\\' -replace '"','\"') + '"' }) -join ',') + ']'
    $idxUri = "https://api.github.com/repos/$($g.owner)/$($g.repo)/contents/$($g.path)/_index.json"
    $sha = $null
    try { $gx = Invoke-RestMethod -Uri ($idxUri + "?ref=$($g.branch)") -Headers $h -Method Get -TimeoutSec 15; $sha = $gx.sha } catch {}
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
    $body = @{ message = 'update _index'; content = $b64; branch = $g.branch }
    if ($sha) { $body.sha = $sha }
    try { Invoke-RestMethod -Uri $idxUri -Headers $h -Method Put -Body ($body | ConvertTo-Json) -ContentType 'application/json' -TimeoutSec 20 | Out-Null } catch { Log ('index put fail: ' + $_.Exception.Message) }
}

function Build-Json {
    $mem = ($global:cmbMem.Text.Trim() -replace '以上','')
    $ssd = ($global:cmbSsd.Text.Trim() -replace '以上','')
    if ($global:chkSsdGte.Checked -and ($ssd -match '^\d+$') -and ([int]$ssd -gt 0)) { $ssd = "$ssd 以上" -replace ' ','' }
    $hdd = 0; [void][int]::TryParse(($global:txtHdd.Text.Trim()), [ref]$hdd)
    $chg = 50; [void][int]::TryParse(($global:txtChg.Text.Trim()), [ref]$chg)
    $bh  = 40; [void][int]::TryParse(($global:txtBh.Text.Trim()),  [ref]$bh)
    $osText = ($global:cmbOs.Text.Trim() -replace '以上','' -replace '以下','').Trim()
    $osOp = [string]$global:cmbOsOp.Text
    if (($osOp -eq '以上' -or $osOp -eq '以下') -and ($osText -match '\d\dH\d')) { $osText = $osText + $osOp }
    $obj = [ordered]@{
        case             = Get-FinalCaseName
        model            = $global:cmbModel.Text.Trim()
        cpu              = $global:cmbCpu.Text.Trim()
        memory           = $mem
        ssd              = $ssd
        hddGB            = $hdd
        os               = $osText
        office           = [bool]$global:chkOffice.Checked
        pkKeyword        = $global:txtPk.Text.Trim()
        note             = $global:txtNote.Text.Trim()
        manufacturer     = $global:cmbMaker.Text.Trim()
        screenSize       = $global:cmbScreen.Text.Trim()
        resolution       = $global:cmbRes.Text.Trim()
        gpu              = [bool]$global:chkGpu.Checked
        camera           = [bool]$global:chkCam.Checked
        wifi             = [bool]$global:chkWifi.Checked
        bluetooth        = [bool]$global:chkBt.Checked
        wiredLan         = [bool]$global:chkLan.Checked
        chargeMin        = $chg
        batteryHealthMin = $bh
    }
    return ($obj | ConvertTo-Json -Depth 5)
}

function Refresh-CaseList {
    $cur = $global:txtCase.Text
    $global:txtCase.Items.Clear()
    $g = Get-GhParams
    if ($g.owner -and $g.repo) {
        try {
            $api = "https://api.github.com/repos/$($g.owner)/$($g.repo)/contents/$($g.path)?ref=$($g.branch)"
            $h = @{ 'User-Agent'='pc-setup'; Accept='application/vnd.github+json' }
            if ($g.token) { $h.Authorization = "Bearer $($g.token)" }
            $r = Invoke-RestMethod -Uri $api -Headers $h -TimeoutSec 10
            foreach ($n in (@($r | Where-Object { $_.name -match '\.json$' } | ForEach-Object { $_.name -replace '\.json$','' }) | Sort-Object)) { [void]$global:txtCase.Items.Add($n) }
        } catch { Log ('refresh list fail: ' + $_.Exception.Message) }
    }
    $global:txtCase.Text = $cur
}

$global:txtCase.Add_TextChanged({ Update-Final })
$global:dtp.Add_ValueChanged({ Update-Final })
$global:chkDate.Add_CheckedChanged({ Update-Final })

$btnSaveGh.Add_Click({
    $g = Get-GhParams
    if (-not $g.owner -or -not $g.repo) { Set-Status 'owner と repo は必須です。' 'err'; return }
    try {
        ($g | ConvertTo-Json) | Out-File -LiteralPath $global:ghPath -Encoding UTF8
        Set-Status "GitHub設定を保存しました（token込み・このPCのみ）: $global:ghPath" 'ok'
        Refresh-CaseList
    } catch { Set-Status ('保存失敗: ' + $_.Exception.Message) 'err' }
})

$btnDist.Add_Click({
    $g = Get-GhParams
    if (-not $g.owner -or -not $g.repo) { Set-Status 'owner と repo は必須です。' 'err'; return }
    $dist = [ordered]@{ owner=$g.owner; repo=$g.repo; branch=$g.branch; path=$g.path }
    try {
        $p = Join-Path $global:dataDir '_github.json'
        ($dist | ConvertTo-Json) | Out-File -LiteralPath $p -Encoding UTF8
        Set-Status "配布用 _github.json（token無し）を出力しました。検査USBに入れてください: $p" 'ok'
    } catch { Set-Status ('出力失敗: ' + $_.Exception.Message) 'err' }
})

$btnLoad.Add_Click({
    $name = $global:txtCase.Text.Trim()
    if (-not $name) { Set-Status '案件名を入力/選択してください。' 'err'; return }
    $g = Get-GhParams
    $safe = ($name -replace '[\\/:*?"<>|]','_')
    $text = $null
    if ($g.owner -and $g.repo) {
        try {
            $raw = "https://raw.githubusercontent.com/$($g.owner)/$($g.repo)/$($g.branch)/$($g.path)/$safe.json?cb=" + [DateTime]::UtcNow.Ticks
            $text = (Invoke-WebRequest -Uri $raw -Headers @{ 'User-Agent'='pc-setup' } -UseBasicParsing -TimeoutSec 12).Content
        } catch { Log ('load raw fail: ' + $_.Exception.Message) }
    }
    if (-not $text) {
        $cf = Join-Path $global:cacheDir ($safe + '.json')
        if (Test-Path $cf) { try { $text = Get-Content -LiteralPath $cf -Raw -Encoding UTF8 } catch {} }
    }
    if (-not $text) { Set-Status "『$name』を取得できませんでした。" 'err'; return }
    try {
        $c = $text | ConvertFrom-Json
        $global:chkDate.Checked = $false  # 既存名はそのまま使う
        $global:cmbModel.Text = [string]$c.model
        $global:cmbCpu.Text = [string]$c.cpu
        $global:cmbMem.Text = ([string]$c.memory -replace '以上','').Trim()
        $sv = [string]$c.ssd
        if ($sv -match '以上') { $global:chkSsdGte.Checked = $true; $global:cmbSsd.Text = ($sv -replace '以上','').Trim() }
        else { $global:chkSsdGte.Checked = $false; $global:cmbSsd.Text = $sv.Trim() }
        $global:txtHdd.Text = [string]([int]$c.hddGB)
        $osv = [string]$c.os
        if     ($osv -match '以上') { $global:cmbOsOp.Text = '以上'; $osv = ($osv -replace '以上','').Trim() }
        elseif ($osv -match '以下') { $global:cmbOsOp.Text = '以下'; $osv = ($osv -replace '以下','').Trim() }
        else                        { $global:cmbOsOp.Text = 'ちょうど' }
        $global:cmbOs.Text  = $osv
        $global:chkOffice.Checked = [bool]$c.office
        if ($c.pkKeyword) { $global:txtPk.Text = [string]$c.pkKeyword }
        $global:txtNote.Text  = [string]$c.note
        $global:cmbMaker.Text  = [string]$c.manufacturer
        $global:cmbScreen.Text = [string]$c.screenSize
        $global:cmbRes.Text    = [string]$c.resolution
        if ($null -ne $c.gpu)       { $global:chkGpu.Checked  = [bool]$c.gpu }
        if ($null -ne $c.camera)    { $global:chkCam.Checked  = [bool]$c.camera }
        if ($null -ne $c.wifi)      { $global:chkWifi.Checked = [bool]$c.wifi }
        if ($null -ne $c.bluetooth) { $global:chkBt.Checked   = [bool]$c.bluetooth }
        if ($null -ne $c.wiredLan)  { $global:chkLan.Checked  = [bool]$c.wiredLan }
        if ($c.chargeMin)        { $global:txtChg.Text = [string]([int]$c.chargeMin) }
        if ($c.batteryHealthMin) { $global:txtBh.Text  = [string]([int]$c.batteryHealthMin) }
        Update-Final
        Set-Status "『$name』を読み込みました。編集して保存できます（※日付の自動付与はオフにしました）。" 'ok'
    } catch { Set-Status ('読込失敗（JSON解析）: ' + $_.Exception.Message) 'err' }
})

$btnLocal.Add_Click({
    $name = Get-FinalCaseName
    if (-not $name) { Set-Status '案件名を入力してください。' 'err'; return }
    $safe = ($name -replace '[\\/:*?"<>|]','_')
    try {
        $json = Build-Json
        $p = Join-Path $global:cacheDir ($safe + '.json')
        $json | Out-File -LiteralPath $p -Encoding UTF8
        Set-Status "ローカル（設定キャッシュ）に保存しました: $p" 'ok'
    } catch { Set-Status ('保存失敗: ' + $_.Exception.Message) 'err' }
})

$btnPush.Add_Click({
    $name = Get-FinalCaseName
    if (-not $name) { Set-Status '案件名を入力してください。' 'err'; return }
    $g = Get-GhParams
    if (-not $g.owner -or -not $g.repo) { Set-Status 'owner と repo は必須です。' 'err'; return }
    if (-not $g.token) { Set-Status 'token（PAT）が未入力です。GitHub設定に入力して保存してください。' 'err'; return }
    $safe = ($name -replace '[\\/:*?"<>|]','_')
    $json = Build-Json
    $uri = "https://api.github.com/repos/$($g.owner)/$($g.repo)/contents/$($g.path)/$safe.json"
    $h = @{ Authorization = "Bearer $($g.token)"; 'User-Agent'='pc-setup'; Accept='application/vnd.github+json' }
    Set-Status '送信中...' 'info'
    $sha = $null
    try { $gx = Invoke-RestMethod -Uri ($uri + "?ref=$($g.branch)") -Headers $h -Method Get -TimeoutSec 15; $sha = $gx.sha } catch {}
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
    $body = @{ message = "set $safe"; content = $b64; branch = $g.branch }
    if ($sha) { $body.sha = $sha }
    try {
        $resp = Invoke-RestMethod -Uri $uri -Headers $h -Method Put -Body ($body | ConvertTo-Json) -ContentType 'application/json' -TimeoutSec 25
        $act = $(if ($sha) { '更新' } else { '新規作成' })
        Set-Status "✓ GitHubへ$act しました: $($g.path)/$safe.json" 'ok'
        try { $json | Out-File -LiteralPath (Join-Path $global:cacheDir ($safe + '.json')) -Encoding UTF8 } catch {}
        Update-CaseIndex
        Refresh-CaseList
    } catch {
        $msg = $_.Exception.Message
        $detail = ''
        try { $detail = $_.ErrorDetails.Message } catch {}
        Set-Status ("送信エラー: $msg " + $detail + " ／ owner/repo/path/branch/token（権限 Contents:Read and write）をご確認ください。") 'err'
    }
})

$btnDel.Add_Click({
    $name = $global:txtCase.Text.Trim()
    if (-not $name) { Set-Status '削除する案件名を選択/入力してください。' 'err'; return }
    $g = Get-GhParams
    if (-not $g.owner -or -not $g.repo) { Set-Status 'owner と repo は必須です。' 'err'; return }
    if (-not $g.token) { Set-Status 'token（PAT）が未入力です。GitHub設定に入力して保存してください。' 'err'; return }
    $r = [System.Windows.Forms.MessageBox]::Show(("『" + $name + "』をGitHubから削除します。よろしいですか？`n（この操作は元に戻せません）"), '削除の確認', 'YesNo', 'Warning')
    if ($r -ne [System.Windows.Forms.DialogResult]::Yes) { return }
    $safe = ($name -replace '[\\/:*?"<>|]','_')
    $uri = "https://api.github.com/repos/$($g.owner)/$($g.repo)/contents/$($g.path)/$safe.json"
    $h = @{ Authorization = "Bearer $($g.token)"; 'User-Agent'='pc-setup'; Accept='application/vnd.github+json' }
    Set-Status '削除中...' 'info'
    $sha = $null
    try { $gx = Invoke-RestMethod -Uri ($uri + "?ref=$($g.branch)") -Headers $h -Method Get -TimeoutSec 15; $sha = $gx.sha } catch {}
    if (-not $sha) { Set-Status ("『" + $name + "』がGitHubに見つかりませんでした。") 'err'; return }
    $body = @{ message = "delete $safe"; sha = $sha; branch = $g.branch }
    try {
        Invoke-RestMethod -Uri $uri -Headers $h -Method Delete -Body ($body | ConvertTo-Json) -ContentType 'application/json' -TimeoutSec 20 | Out-Null
        Set-Status ("✓ 削除しました: $($g.path)/$safe.json") 'ok'
        try { Remove-Item -LiteralPath (Join-Path $global:cacheDir ($safe + '.json')) -ErrorAction SilentlyContinue } catch {}
        $global:txtCase.Text = ''
        Update-Final
        Update-CaseIndex
        Refresh-CaseList
    } catch {
        $msg = $_.Exception.Message; $detail = ''
        try { $detail = $_.ErrorDetails.Message } catch {}
        Set-Status ("削除エラー: $msg " + $detail) 'err'
    }
})

function Get-PythonExe {
    foreach ($c in 'py','python','python3') {
        try {
            $v = & $c --version 2>&1
            if (($LASTEXITCODE -eq 0) -or ("$v" -match 'Python')) { return $c }
        } catch {}
    }
    return $null
}

function Run-Kin([string[]]$kargs) {
    $cli = Join-Path $global:dataDir 'kin_cli.py'
    if (-not (Test-Path $cli)) { throw 'kin_cli.py が見つかりません（セットアップと同じ場所に置いてください）' }
    $py = Get-PythonExe
    if (-not $py) { throw 'Python が見つかりません（python / py を入れてください）' }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $py
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $psi.WorkingDirectory = $global:baseDir
    $argline = '"' + $cli + '"'
    foreach ($a in $kargs) { $argline += ' "' + ([string]$a).Replace('"','\"') + '"' }
    $psi.Arguments = $argline
    $p = [System.Diagnostics.Process]::Start($psi)
    $out = $p.StandardOutput.ReadToEnd()
    $err = $p.StandardError.ReadToEnd()
    $p.WaitForExit()
    if (-not $out.Trim()) { throw ('kin_cli 出力なし ' + $err) }
    $obj = $out | ConvertFrom-Json
    if ($obj.error) { throw ([string]$obj.error) }
    return $obj
}

function Show-KintoneSettings {
    $kf = Join-Path $global:dataDir '_kintone.json'
    $d=''; $u=''; $pw=''; $tok=''; $app='11'
    if (Test-Path $kf) {
        try { $j = Get-Content -LiteralPath $kf -Raw -Encoding UTF8 | ConvertFrom-Json
              $d=[string]$j.domain; $u=[string]$j.username; $pw=[string]$j.password; $tok=[string]$j.api_token
              if ($j.app_id) { $app=[string][int]$j.app_id } } catch {}
    }
    $f = New-Object System.Windows.Forms.Form
    $f.Text='kintone接続設定（管理PCのみ・USBには入りません）'; $f.StartPosition='CenterParent'
    $f.Size=New-Object System.Drawing.Size(560,330); $f.FormBorderStyle='FixedDialog'
    $f.MaximizeBox=$false; $f.MinimizeBox=$false; $f.BackColor=[System.Drawing.Color]::White
    $f.Font=New-Object System.Drawing.Font('Yu Gothic UI',10)
    $f.Controls.Add((New-Label 'ドメイン（○○.cybozu.com）' 16 20 220))
    $td=New-Text 240 18 290 $d; $f.Controls.Add($td)
    $f.Controls.Add((New-Label 'ユーザー名' 16 56 220))
    $tu=New-Text 240 54 290 $u; $f.Controls.Add($tu)
    $f.Controls.Add((New-Label 'パスワード' 16 92 220))
    $tp=New-Text 240 90 290 $pw; $tp.UseSystemPasswordChar=$true; $f.Controls.Add($tp)
    $f.Controls.Add((New-Label 'APIトークン（任意・あれば優先）' 16 128 220))
    $tt=New-Text 240 126 290 $tok; $f.Controls.Add($tt)
    $f.Controls.Add((New-Label '案件管理アプリID' 16 164 220))
    $ta=New-Text 240 162 90 $app; $f.Controls.Add($ta)
    $cs=New-Object System.Windows.Forms.CheckBox; $cs.Text='パスワード表示'; $cs.SetBounds(240,196,160,24); $f.Controls.Add($cs)
    $cs.Add_CheckedChanged({ $tp.UseSystemPasswordChar = -not $cs.Checked })
    $lb=New-Object System.Windows.Forms.Label; $lb.SetBounds(16,228,520,24); $lb.ForeColor=[System.Drawing.Color]::FromArgb(150,20,20); $f.Controls.Add($lb)
    $bs=New-Object System.Windows.Forms.Button; $bs.Text='保存'; $bs.SetBounds(330,258,100,32)
    $bs.BackColor=[System.Drawing.Color]::FromArgb(56,142,60); $bs.ForeColor=[System.Drawing.Color]::White; $f.Controls.Add($bs)
    $bc=New-Object System.Windows.Forms.Button; $bc.Text='閉じる'; $bc.SetBounds(440,258,90,32); $f.Controls.Add($bc)
    $global:kinSaved=$false
    $bs.Add_Click({
        if (-not $td.Text.Trim()) { $lb.Text='ドメインは必須です'; return }
        $ai=11; [void][int]::TryParse($ta.Text.Trim(),[ref]$ai)
        $o=[ordered]@{ domain=$td.Text.Trim(); username=$tu.Text.Trim(); password=$tp.Text; api_token=$tt.Text.Trim(); app_id=$ai }
        try { ($o|ConvertTo-Json)|Out-File -LiteralPath $kf -Encoding UTF8; $global:kinSaved=$true; $f.Close() }
        catch { $lb.Text='保存失敗: '+$_.Exception.Message }
    })
    $bc.Add_Click({ $f.Close() })
    [void]$f.ShowDialog($global:form)
    return $global:kinSaved
}

function Apply-KintoneSpec($s) {
    if (-not $s) { return }
    if ($s.model)  { $global:cmbModel.Text = [string]$s.model }
    if ($s.maker)  { $global:cmbMaker.Text = [string]$s.maker }
    # CPU
    if ($s.cpu -and $s.cpu.family) {
        $gen = $s.cpu.gen
        if ($gen) {
            $t = "$([string]$s.cpu.family) 第${gen}世代"
            if ($s.cpu.gen_op -eq 'gte') { $t += '以上' }
            $global:cmbCpu.Text = $t
        } elseif ($s.cpu.raw) { $global:cmbCpu.Text = [string]$s.cpu.raw }
        else { $global:cmbCpu.Text = [string]$s.cpu.family }
    }
    # メモリ（以上は使わない：数値のみ）
    if ($s.memory_gb -and $s.memory_gb.value) {
        $global:cmbMem.Text = [string][int]$s.memory_gb.value
    }
    # ストレージ（SSDの以上はチェックボックスで表現）
    if ($s.storage) {
        $st = $s.storage
        if ($st.type -eq 'HDD') {
            $global:cmbSsd.Text = '0'; $global:chkSsdGte.Checked = $false
            if ($st.gb) { $global:txtHdd.Text = [string][int]$st.gb }
        } elseif ($st.gb) {
            $global:cmbSsd.Text = [string][int]$st.gb
            $global:chkSsdGte.Checked = ($st.op -eq 'gte')
        }
    }
    if ($s.hdd_gb) { $global:txtHdd.Text = [string][int]$s.hdd_gb }
    # OS
    if ($s.os) {
        $o = $s.os; $parts = @()
        if ($o.name) { $parts += [string]$o.name } else { $parts += 'Windows' }
        if ($o.edition) { $parts += [string]$o.edition }
        if ($o.bit) { $parts += "$([int]$o.bit)bit" }
        if ($o.version) { $parts += [string]$o.version }
        $global:cmbOs.Text = ($parts -join ' ')
    }
    # 画面・解像度
    if ($s.screen_inch) { $global:cmbScreen.Text = [string]$s.screen_inch }
    if ($s.resolution -and $s.resolution.values) {
        $vals = @($s.resolution.values)
        if ($vals.Count -gt 0) { $global:cmbRes.Text = ($vals -join '・') }
    }
    # チェック類（true/false のみ反映。null=記載なしは変更しない）
    if ($s.camera    -is [bool]) { $global:chkCam.Checked  = $s.camera }
    if ($s.wifi      -is [bool]) { $global:chkWifi.Checked = $s.wifi }
    if ($s.bluetooth -is [bool]) { $global:chkBt.Checked   = $s.bluetooth }
    if ($s.wired_lan -is [bool]) { $global:chkLan.Checked  = $s.wired_lan }
    if ($s.office    -is [bool]) { $global:chkOffice.Checked = $s.office }
    Update-Final
    $w = ''
    if ($s.warnings) { $w = '　注意: ' + (@($s.warnings) -join ' / ') }
    Set-Status ("kintoneから反映しました（内容を確認・調整してください）$w") 'ok'
}

function Show-KintoneImport {
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'kintoneから取込'; $f.StartPosition = 'CenterParent'
    $f.Size = New-Object System.Drawing.Size(660, 470); $f.BackColor = [System.Drawing.Color]::White
    $f.Font = New-Object System.Drawing.Font('Yu Gothic UI', 10); $f.FormBorderStyle = 'FixedDialog'
    $f.MaximizeBox = $false; $f.MinimizeBox = $false

    $f.Controls.Add((New-Label '検索' 16 18 40))
    $cMode = New-Object System.Windows.Forms.ComboBox
    $cMode.DropDownStyle = 'DropDownList'; $cMode.SetBounds(58, 16, 100, 26)
    $cMode.Font = New-Object System.Drawing.Font('Yu Gothic UI', 10)
    [void]$cMode.Items.Add('会社名'); [void]$cMode.Items.Add('機種名'); $cMode.SelectedIndex = 0
    $f.Controls.Add($cMode)
    $tKw = New-Text 166 16 294 ''; $f.Controls.Add($tKw)
    $bSearch = New-Object System.Windows.Forms.Button
    $bSearch.Text = '検索'; $bSearch.SetBounds(470, 14, 150, 30); $f.Controls.Add($bSearch)

    $f.Controls.Add((New-Label '案件' 16 56 60))
    $cCase = New-Object System.Windows.Forms.ComboBox
    $cCase.DropDownStyle = 'DropDownList'; $cCase.SetBounds(80, 54, 540, 28)
    $cCase.Font = New-Object System.Drawing.Font('Yu Gothic UI', 10); $f.Controls.Add($cCase)

    $f.Controls.Add((New-Label '機種' 16 94 60))
    $cItem = New-Object System.Windows.Forms.ComboBox
    $cItem.DropDownStyle = 'DropDownList'; $cItem.SetBounds(80, 92, 540, 28)
    $cItem.Font = New-Object System.Drawing.Font('Yu Gothic UI', 10); $f.Controls.Add($cItem)

    $pv = New-Object System.Windows.Forms.TextBox
    $pv.Multiline = $true; $pv.ReadOnly = $true; $pv.ScrollBars = 'Vertical'
    $pv.SetBounds(16, 130, 604, 240); $pv.Font = New-Object System.Drawing.Font('Consolas', 9); $f.Controls.Add($pv)

    $lblK = New-Object System.Windows.Forms.Label
    $lblK.SetBounds(16, 376, 400, 24); $lblK.ForeColor = [System.Drawing.Color]::FromArgb(150,20,20); $f.Controls.Add($lblK)

    $bSet = New-Object System.Windows.Forms.Button
    $bSet.Text = 'kintone接続設定'; $bSet.SetBounds(16, 398, 150, 34); $f.Controls.Add($bSet)
    $bSet.Add_Click({ [void](Show-KintoneSettings) })
    $bOk = New-Object System.Windows.Forms.Button
    $bOk.Text = 'この機種を反映'; $bOk.SetBounds(360, 398, 150, 34)
    $bOk.BackColor = [System.Drawing.Color]::FromArgb(56,142,60); $bOk.ForeColor = [System.Drawing.Color]::White; $f.Controls.Add($bOk)
    $bCancel = New-Object System.Windows.Forms.Button
    $bCancel.Text = '閉じる'; $bCancel.SetBounds(520, 398, 100, 34); $f.Controls.Add($bCancel)

    $caseMap = @{}; $itemMap = @{}; $caseName = @{}; $caseDate = @{}
    $global:kinPicked = $null

    $bSearch.Add_Click({
        $lblK.Text = ''
        $kw = $tKw.Text.Trim()
        $field = $(if ($cMode.Text -eq '機種名') { 'model' } else { 'customer' })
        try {
            $r = Run-Kin @('cases', $kw, $field)
        } catch {
            $lblK.Text = ('取得エラー: ' + $_.Exception.Message)
            return
        }
        $cCase.Items.Clear(); $caseMap.Clear(); $cItem.Items.Clear(); $pv.Text = ''
        foreach ($c in @($r.cases)) {
            $disp = "$($c.name)  ｜  $($c.invoice)  ｜  $($c.date)"
            [void]$cCase.Items.Add($disp); $caseMap[$disp] = $c.id; $caseName[$disp] = [string]$c.name; $caseDate[$disp] = [string]$c.date
        }
        if ($cCase.Items.Count -gt 0) { $cCase.SelectedIndex = 0 } else { $lblK.Text = '該当する案件がありません' }
    })

    $cCase.Add_SelectedIndexChanged({
        $lblK.Text = ''
        $id = $caseMap[$cCase.Text]
        if (-not $id) { return }
        try {
            $r = Run-Kin @('items', "$id")
        } catch {
            $lblK.Text = ('機種取得エラー: ' + $_.Exception.Message)
            return
        }
        $cItem.Items.Clear(); $itemMap.Clear(); $pv.Text = ''
        foreach ($it in @($r.items)) {
            $disp = "[$($it.index)] $($it.item_name)"
            [void]$cItem.Items.Add($disp); $itemMap[$disp] = $it.spec
        }
        if ($cItem.Items.Count -gt 0) { $cItem.SelectedIndex = 0 }
    })

    $cItem.Add_SelectedIndexChanged({
        $sp = $itemMap[$cItem.Text]
        if ($sp) { try { $pv.Text = ($sp | ConvertTo-Json -Depth 6) } catch { $pv.Text = '' } }
        else { $pv.Text = '(この行にスペック情報はありません)' }
    })

    $bOk.Add_Click({
        $global:kinPicked = $itemMap[$cItem.Text]
        if (-not $global:kinPicked) { $lblK.Text = '機種を選んでください'; return }
        $nm = $caseName[$cCase.Text]
        if ($nm) { $global:txtCase.Text = $nm }
        $dt = $caseDate[$cCase.Text]
        if ($dt) {
            $parsed = [datetime]::MinValue
            if ([datetime]::TryParse($dt, [ref]$parsed)) { try { $global:dtp.Value = $parsed } catch {} }
        }
        $f.Close()
    })
    $bCancel.Add_Click({ $global:kinPicked = $null; $f.Close() })
    $f.AcceptButton = $bSearch
    if (-not (Test-Path (Join-Path $global:dataDir '_kintone.json'))) { [void](Show-KintoneSettings) }
    [void]$f.ShowDialog($global:form)
    return $global:kinPicked
}

$btnKin.Add_Click({
    $sp = Show-KintoneImport
    if ($sp) { Apply-KintoneSpec $sp }
})

Update-Final
Refresh-CaseList
[void]$global:form.ShowDialog()
