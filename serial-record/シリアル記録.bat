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
 シリアル記録ツール v2
 - 筐体名＋シリアルを案件ファイルに記録（ローカル/USB）
 - 「スプシに一括送信」で Apps Script WebアプリへPOST → 日付+保存名で新シート作成・全件記入
#>

function Log([string]$m) {
    try { Add-Content -LiteralPath $global:LogPath -Value ((Get-Date -Format 'HH:mm:ss.fff') + ' ' + $m) -Encoding UTF8 } catch {}
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
try { [System.Windows.Forms.Application]::EnableVisualStyles() } catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

# 保存先（batと同じ場所）
$global:baseDir = $env:SELFDIR
if (-not $global:baseDir) { $global:baseDir = (Get-Location).Path }
if (-not $global:baseDir) { $global:baseDir = $PSScriptRoot }
if ($global:baseDir) { $global:baseDir = $global:baseDir.TrimEnd('\') }
# ログは専用サブフォルダに蓄積
$global:logDir = Join-Path $global:baseDir 'シリアルログ'
try { if (-not (Test-Path $global:logDir)) { New-Item -ItemType Directory -Path $global:logDir -Force | Out-Null } } catch { $global:logDir = $global:baseDir }

function Get-SerialInfo {
    $serial = ''; $manu = ''; $model = ''; $ver = ''
    try {
        $bios = Get-CimInstance Win32_BIOS -OperationTimeoutSec 8 -ErrorAction Stop
        $serial = "$($bios.SerialNumber)".Trim()
    } catch {}
    if (-not $serial -or $serial -match '^(0+|To be filled.*|Default string|None|System Serial Number)$') {
        try { $enc = Get-CimInstance Win32_SystemEnclosure -OperationTimeoutSec 8 -ErrorAction SilentlyContinue | Select-Object -First 1
              if ($enc -and "$($enc.SerialNumber)".Trim()) { $serial = "$($enc.SerialNumber)".Trim() } } catch {}
    }
    $family = ''
    try {
        $cs = Get-CimInstance Win32_ComputerSystem -OperationTimeoutSec 8 -ErrorAction Stop
        $manu = "$($cs.Manufacturer)".Trim(); $model = "$($cs.Model)".Trim(); $family = "$($cs.SystemFamily)".Trim()
    } catch {}
    try {
        $csp = Get-CimInstance Win32_ComputerSystemProduct -OperationTimeoutSec 8 -ErrorAction SilentlyContinue
        $ver = "$($csp.Version)".Trim()
    } catch {}
    if (-not $serial) { $serial = '(取得できず)' }

    $bad = 'To be filled|Default string|Default|None|System Product|^O\.E\.M\.$|^\s*$'
    # 品名を推定（型番コードより人が読める名前を優先）
    $pretty = ''
    # Lenovoは Version が品名、Model は型番(20VE等)なので Version を優先
    if (-not $pretty -and ($manu -match 'LENOVO') -and $ver -and ($ver -notmatch $bad)) { $pretty = $ver }
    # Model が品名っぽい(スペースや長めの名前)ならそれを使用
    if (-not $pretty -and $model -and ($model -notmatch $bad) -and ($model -notmatch '^[0-9A-Za-z\-]{2,8}$')) { $pretty = $model }
    # SystemFamily / Version / Model の順でフォールバック
    if (-not $pretty -and $family -and ($family -notmatch $bad)) { $pretty = $family }
    if (-not $pretty -and $ver -and ($ver -notmatch $bad)) { $pretty = $ver }
    if (-not $pretty) { $pretty = $model }

    $kyotai = ("$manu $pretty").Trim()
    if (-not $kyotai) { $kyotai = '(取得できず)' }
    return [pscustomobject]@{ Serial = $serial; Kyotai = $kyotai; Model = $model }
}

function Get-CasePath([string]$name, [string]$dateCompact) {
    if (-not $global:logDir) { $global:logDir = $global:baseDir }
    $safe = ($name -replace '[\\/:*?"<>|]', '_').Trim()
    if (-not $safe) { $safe = '未分類' }
    if (-not $dateCompact) { $dateCompact = (Get-Date).ToString('yyyyMMdd') }
    return (Join-Path $global:logDir ($safe + $dateCompact + ".txt"))
}

function Get-CaseRows([string]$path) {
    # 返り値: 配列 of @{ Kyotai=; Serial= }
    $rows = @()
    if (-not (Test-Path $path)) { return $rows }
    try {
        foreach ($line in (Get-Content -LiteralPath $path -Encoding UTF8)) {
            $l = $line.Trim()
            if (-not $l -or $l.StartsWith('#')) { continue }
            $parts = $l -split "`t"
            if ($parts.Count -ge 2) { $rows += @{ Kyotai = $parts[0]; Serial = $parts[1] } }
            else { $rows += @{ Kyotai = ''; Serial = $parts[0] } }
        }
    } catch {}
    return $rows
}

$global:info = Get-SerialInfo

$form = New-Object System.Windows.Forms.Form
$form.Text = "シリアル記録"
$form.StartPosition = 'CenterScreen'
$form.Size = New-Object System.Drawing.Size(720, 648)
$form.BackColor = [System.Drawing.Color]::White
$form.Font = New-Object System.Drawing.Font("Yu Gothic UI", 11)
$form.TopMost = $true
$form.Add_Shown({ $form.Activate() })

$lblCap = New-Object System.Windows.Forms.Label
$lblCap.Text = "このPCのシリアル番号"
$lblCap.SetBounds(20, 14, 300, 22); $form.Controls.Add($lblCap)

$txtSerial = New-Object System.Windows.Forms.TextBox
$txtSerial.Text = $global:info.Serial; $txtSerial.ReadOnly = $true
$txtSerial.Font = New-Object System.Drawing.Font("Consolas", 20, [System.Drawing.FontStyle]::Bold)
$txtSerial.SetBounds(20, 38, 660, 44); $form.Controls.Add($txtSerial)

$lblModel = New-Object System.Windows.Forms.Label
$lblModel.Text = "筐体名: $($global:info.Kyotai)"
$lblModel.SetBounds(20, 90, 660, 24); $form.Controls.Add($lblModel)

$lblCase = New-Object System.Windows.Forms.Label
$lblCase.Text = "案件名/保存名:"; $lblCase.SetBounds(20, 130, 110, 28); $form.Controls.Add($lblCase)

$global:cmbCase = New-Object System.Windows.Forms.ComboBox
$global:cmbCase.DropDownStyle = 'DropDown'
$global:cmbCase.SetBounds(136, 126, 420, 32)
$global:cmbCase.Font = New-Object System.Drawing.Font("Yu Gothic UI", 12)
foreach ($f in (Get-ChildItem -LiteralPath $global:logDir -Filter '*.txt' -File -ErrorAction SilentlyContinue |
      Where-Object { $_.Name -notmatch '^(_last_case|_webapp|_lastdate|debug_log|error_log)' } | Sort-Object Name)) {
    $bn = $f.BaseName
    $mm = [regex]::Match($bn, '^(.*?)(\d{8})$')
    $nm = if ($mm.Success) { $mm.Groups[1].Value } else { $bn }
    if ($nm -and (-not $global:cmbCase.Items.Contains($nm))) { [void]$global:cmbCase.Items.Add($nm) }
}
$global:lastPath = Join-Path $global:baseDir '_last_case.txt'
if (Test-Path $global:lastPath) { try { $global:cmbCase.Text = (Get-Content -LiteralPath $global:lastPath -Raw -Encoding UTF8).Trim() } catch {} }
if (-not $global:cmbCase.Text -and $global:cmbCase.Items.Count -gt 0) { $global:cmbCase.SelectedIndex = 0 }
$form.Controls.Add($global:cmbCase)

$lblDate = New-Object System.Windows.Forms.Label
$lblDate.Text = "日付:"; $lblDate.SetBounds(20, 170, 110, 28); $form.Controls.Add($lblDate)
$global:dtp = New-Object System.Windows.Forms.DateTimePicker
$global:dtp.Format = 'Custom'; $global:dtp.CustomFormat = 'yyyy-MM-dd'
$global:dtp.SetBounds(136, 166, 180, 30)
$global:dtp.Font = New-Object System.Drawing.Font("Yu Gothic UI", 12)
# 前回選んだ日付を記憶（_lastdate.txt）
$global:datePath = Join-Path $global:baseDir '_lastdate.txt'
if (Test-Path $global:datePath) {
    try {
        $d = (Get-Content -LiteralPath $global:datePath -Raw -Encoding UTF8).Trim()
        $dt = [datetime]::MinValue
        if ([datetime]::TryParseExact($d, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::None, [ref]$dt)) {
            $global:dtp.Value = $dt
        }
    } catch {}
}
$form.Controls.Add($global:dtp)

$lblUrl = New-Object System.Windows.Forms.Label
$lblUrl.Text = "スプシURL:"; $lblUrl.SetBounds(20, 208, 110, 28); $form.Controls.Add($lblUrl)

$global:txtUrl = New-Object System.Windows.Forms.TextBox
$global:txtUrl.SetBounds(136, 204, 544, 30)
$global:urlPath = Join-Path $global:baseDir '_webapp.txt'
$global:defaultUrl = 'https://script.google.com/macros/s/REDACTED/exec'
if (Test-Path $global:urlPath) {
    try { $global:txtUrl.Text = (Get-Content -LiteralPath $global:urlPath -Raw -Encoding UTF8).Trim() } catch {}
}
if (-not $global:txtUrl.Text) { $global:txtUrl.Text = $global:defaultUrl }
$form.Controls.Add($global:txtUrl)

$global:lblCount = New-Object System.Windows.Forms.Label
$global:lblCount.SetBounds(136, 240, 544, 24)
$global:lblCount.ForeColor = [System.Drawing.Color]::FromArgb(80, 80, 80)
$form.Controls.Add($global:lblCount)

function Update-Count {
    $p = Get-CasePath $global:cmbCase.Text ($global:dtp.Value.ToString('yyyyMMdd'))
    $n = @(Get-CaseRows $p).Count
    $global:lblCount.Text = "この案件の記録: $n 件   （保存先: $([IO.Path]::GetFileName($p))）"
}
Update-Count
$global:cmbCase.Add_TextChanged({ Update-Count })
$global:dtp.Add_ValueChanged({
    try { $global:dtp.Value.ToString('yyyy-MM-dd') | Out-File -LiteralPath $global:datePath -Encoding UTF8 } catch {}
    Update-Count
})

$global:lblStatus = New-Object System.Windows.Forms.Label
$global:lblStatus.SetBounds(20, 272, 660, 28)
$global:lblStatus.Font = New-Object System.Drawing.Font("Yu Gothic UI", 12, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($global:lblStatus)

# 行1: 追加 / 開く / 保存先 / 消す
$btnAdd = New-Object System.Windows.Forms.Button
$btnAdd.Text = "ログに追加(&A)"; $btnAdd.SetBounds(20, 308, 200, 54)
$btnAdd.Font = New-Object System.Drawing.Font("Yu Gothic UI", 13, [System.Drawing.FontStyle]::Bold)
$btnAdd.Add_Click({
    $case = $global:cmbCase.Text.Trim()
    if (-not $case) { [System.Windows.Forms.MessageBox]::Show("案件名を入力してください。","案件名") | Out-Null; return }
    $p = Get-CasePath $case ($global:dtp.Value.ToString('yyyyMMdd'))
    $dup = $false
    if (Test-Path $p) { try { $dup = @(Get-CaseRows $p | Where-Object { $_.Serial -eq $global:info.Serial }).Count -gt 0 } catch {} }
    if ($dup) {
        # 既に同じシリアルがある → そのまま（重複させない）
        Update-Count
        $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(20, 110, 40)
        $global:lblStatus.Text = "✓ 保存済み（そのまま）: $($global:info.Serial)"
        return
    }
    ("{0}`t{1}" -f $global:info.Kyotai, $global:info.Serial) | Out-File -LiteralPath $p -Append -Encoding UTF8
    try { $case | Out-File -LiteralPath $global:lastPath -Encoding UTF8 } catch {}
    try { $global:dtp.Value.ToString('yyyy-MM-dd') | Out-File -LiteralPath $global:datePath -Encoding UTF8 } catch {}
    Update-Count
    $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(20, 110, 40)
    $global:lblStatus.Text = "✓ 追加: $($global:info.Kyotai) / $($global:info.Serial)"
})
$form.Controls.Add($btnAdd)

$btnOpen = New-Object System.Windows.Forms.Button
$btnOpen.Text = "ログを開く"; $btnOpen.SetBounds(232, 308, 140, 54)
$btnOpen.Add_Click({
    $p = Get-CasePath $global:cmbCase.Text ($global:dtp.Value.ToString('yyyyMMdd'))
    if (Test-Path $p) { Start-Process notepad.exe $p } else { [System.Windows.Forms.MessageBox]::Show("まだ記録がありません。","ログ") | Out-Null }
})
$form.Controls.Add($btnOpen)

$btnFolder = New-Object System.Windows.Forms.Button
$btnFolder.Text = "保存先を開く"; $btnFolder.SetBounds(384, 308, 140, 54)
$btnFolder.Add_Click({ try { Start-Process explorer.exe $global:logDir } catch {} })
$form.Controls.Add($btnFolder)

$btnClear = New-Object System.Windows.Forms.Button
$btnClear.Text = "ログを消す(&D)"; $btnClear.SetBounds(536, 308, 144, 54)
$btnClear.ForeColor = [System.Drawing.Color]::FromArgb(150, 20, 20)
$btnClear.Add_Click({
    $case = $global:cmbCase.Text.Trim(); $p = Get-CasePath $case ($global:dtp.Value.ToString('yyyyMMdd'))
    if (-not (Test-Path $p)) { [System.Windows.Forms.MessageBox]::Show("消すログがありません。","ログ") | Out-Null; return }
    $n = @(Get-CaseRows $p).Count
    $r = [System.Windows.Forms.MessageBox]::Show("案件「$case」のログ（$n 件）を削除します。よろしいですか？","確認",'YesNo','Warning')
    if ($r -ne 'Yes') { return }
    try { Remove-Item -LiteralPath $p -Force -ErrorAction Stop } catch {}
    Update-Count
    $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(150, 20, 20)
    $global:lblStatus.Text = "この案件のログを削除しました。"
})
$form.Controls.Add($btnClear)

# 行2: スプシに一括送信
$btnSend = New-Object System.Windows.Forms.Button
$btnSend.Text = "スプシに一括送信(&S)"; $btnSend.SetBounds(20, 374, 350, 56)
$btnSend.Font = New-Object System.Drawing.Font("Yu Gothic UI", 13, [System.Drawing.FontStyle]::Bold)
$btnSend.BackColor = [System.Drawing.Color]::FromArgb(56, 142, 60)
$btnSend.ForeColor = [System.Drawing.Color]::White
$btnSend.Add_Click({
    $case = $global:cmbCase.Text.Trim()
    $url = $global:txtUrl.Text.Trim()
    if (-not $case) { [System.Windows.Forms.MessageBox]::Show("案件名/保存名を入力してください。","保存名") | Out-Null; return }
    if (-not $url -or $url -notmatch '^https?://') { [System.Windows.Forms.MessageBox]::Show("スプシURL（Apps ScriptのWebアプリURL）を入力してください。","URL") | Out-Null; return }
    $p = Get-CasePath $case ($global:dtp.Value.ToString('yyyyMMdd'))
    $rows = @(Get-CaseRows $p)
    if ($rows.Count -eq 0) { [System.Windows.Forms.MessageBox]::Show("送信する記録がありません。先に「ログに追加」してください。","送信") | Out-Null; return }
    $conf = [System.Windows.Forms.MessageBox]::Show("案件「$case」の $($rows.Count) 件を、日付+名前の新しいシートに送信します。よろしいですか？","送信の確認",'YesNo','Question')
    if ($conf -ne 'Yes') { return }
    # URLを記憶
    try { $url | Out-File -LiteralPath $global:urlPath -Encoding UTF8 } catch {}
    $payloadRows = @()
    foreach ($r in $rows) { $payloadRows += @{ model = $r.Kyotai; serial = $r.Serial } }
    $dateStr = $global:dtp.Value.ToString('yyyy-MM-dd')
    $body = @{ name = $case; date = $dateStr; rows = $payloadRows } | ConvertTo-Json -Depth 5
    $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(40, 40, 120)
    $global:lblStatus.Text = "送信中..."
    $form.Refresh()
    try {
        $resp = Invoke-RestMethod -Uri $url -Method Post -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 40
        if ($resp.ok) {
            $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(20, 110, 40)
            $global:lblStatus.Text = "✓ 送信完了: 『$($resp.sheet)』に追記 $($resp.added) 件（重複スキップ $($resp.skipped) 件）"
        } else {
            $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(150, 20, 20)
            $global:lblStatus.Text = "送信エラー: $($resp.error)"
        }
    } catch {
        $global:lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(150, 20, 20)
        $global:lblStatus.Text = "送信失敗: " + $_.Exception.Message
        Log ("send fail: " + $_.Exception.Message)
    }
})
$form.Controls.Add($btnSend)

$btnClose = New-Object System.Windows.Forms.Button
$btnClose.Text = "閉じる (Esc)"; $btnClose.SetBounds(510, 374, 170, 56)
$btnClose.Add_Click({ $form.Close() })
$form.Controls.Add($btnClose)
$form.CancelButton = $btnClose

# 追加忘れ防止: 閉じるときに、このPCのシリアルが未保存なら注意
$form.Add_FormClosing({
    param($sender, $e)
    try {
        $case = $global:cmbCase.Text.Trim()
        $saved = $false
        if ($case) {
            $p = Get-CasePath $case ($global:dtp.Value.ToString('yyyyMMdd'))
            if (Test-Path $p) { $saved = @(Get-CaseRows $p | Where-Object { $_.Serial -eq $global:info.Serial }).Count -gt 0 }
        }
        if ($saved) { return }
        $r = [System.Windows.Forms.MessageBox]::Show(
            "このPCのシリアル（$($global:info.Serial)）がまだ保存されていません。`n`n保存して閉じますか？`n[はい]=保存して閉じる  [いいえ]=保存せず閉じる  [キャンセル]=閉じない",
            "保存のご確認（追加忘れ防止）", 'YesNoCancel', 'Warning')
        if ($r -eq 'Cancel') { $e.Cancel = $true; return }
        if ($r -eq 'Yes') {
            if (-not $case) {
                [System.Windows.Forms.MessageBox]::Show("案件名が未入力のため保存できません。案件名を入れてから保存してください。","保存できません",'OK','Warning') | Out-Null
                $e.Cancel = $true; return
            }
            $p = Get-CasePath $case ($global:dtp.Value.ToString('yyyyMMdd'))
            ("{0}`t{1}" -f $global:info.Kyotai, $global:info.Serial) | Out-File -LiteralPath $p -Append -Encoding UTF8
            try { $case | Out-File -LiteralPath $global:lastPath -Encoding UTF8 } catch {}
        }
    } catch {}
})

$note = New-Object System.Windows.Forms.Label
$note.SetBounds(20, 444, 660, 140)
$note.Font = New-Object System.Drawing.Font("Yu Gothic UI", 9)
$note.ForeColor = [System.Drawing.Color]::FromArgb(90, 90, 90)
$note.Text = "・各PCで「ログに追加(Alt+A)」→ 筐体名＋シリアルを案件ファイルに記録（オフライン可）。`n・ネットのあるPCで「スプシに一括送信(Alt+S)」→ 日付+保存名で新しいシートを作成し、貯めた全件を記入。`n・スプシURLは Apps Script のWebアプリURL（初回に貼り付け、以後記憶）。`n・ログはサブフォルダ「シリアルログ」に「案件名＋日付」ごとの別ファイルで蓄積。案件/日付を変えると別ファイル。「保存先を開く」でフォルダ、「ログを消す(Alt+D)」で削除。`n・追加忘れ防止: 同じシリアルは二重登録しません。閉じるとき未保存だと確認。`n・筐体名は型番ではなく品名を自動で取得して表示します。"
$form.Controls.Add($note)

[void]$form.ShowDialog()
