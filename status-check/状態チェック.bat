@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -STA -Command "$log='%~dp0debug_log.txt'; $global:LogPath=$log; ('01 started '+(Get-Date)) | Out-File $log -Encoding utf8; $s=[IO.File]::ReadAllText('%~f0',[Text.Encoding]::UTF8); $m=[char]35+'PSMARKER'; $i=$s.IndexOf($m); ('02 idx='+$i) | Out-File $log -Append -Encoding utf8; if($i -lt 0){ exit 1 }; $code=$s.Substring($i+$m.Length); ('03 len='+$code.Length) | Out-File $log -Append -Encoding utf8; try{ Invoke-Expression $code }catch{ ('99 ERR '+$_.Exception.Message) | Out-File $log -Append -Encoding utf8 }"
goto :eof
#PSMARKER
<#
 状態チェック版（案件設定なし）
 - CPU/メモリ/SSD/カメラ/ライセンス/デバマネ/無線WiFi/バッテリー健康度/充電/フォルダ確認
 - 判定: 白(OK) / 黄(要確認) / 赤(NG)
 - フォルダ確認: 画像・動画があれば明記して完全削除
#>

function Log([string]$m) {
    try { Add-Content -LiteralPath $global:LogPath -Value ((Get-Date -Format 'HH:mm:ss.fff') + ' ' + $m) -Encoding UTF8 } catch {}
}
Log 'body: start'

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
try { [System.Windows.Forms.Application]::EnableVisualStyles() } catch {}

$Title = "PC状態チェック（設定なし）"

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

# 各チェックは @{ Text=表示; Status='WHITE'|'YELLOW'|'RED'|'INFO' } を返す
function Check-Item([string]$type) {
    try {
        switch ($type) {

            'CPU' {
                $n = (Get-CimInstance Win32_Processor -OperationTimeoutSec 8 -ErrorAction Stop | Select-Object -First 1).Name
                return @{ Text = "$n"; Status = 'INFO' }
            }

            'Memory' {
                $bytes = (Get-CimInstance Win32_PhysicalMemory -OperationTimeoutSec 8 -ErrorAction Stop | Measure-Object -Property Capacity -Sum).Sum
                $gb = [math]::Round($bytes / 1GB)
                return @{ Text = "$gb GB"; Status = 'INFO' }
            }

            'Disk' {
                $sysNum = $null
                try {
                    $sys = Get-CimInstance -Namespace 'root\Microsoft\Windows\Storage' -ClassName MSFT_Disk -OperationTimeoutSec 8 -ErrorAction Stop |
                           Where-Object { $_.IsSystem -eq $true -or $_.IsBoot -eq $true } | Select-Object -First 1
                    if ($sys) { $sysNum = [string]$sys.Number }
                } catch {}
                $disks = $null
                try { $disks = Get-CimInstance -Namespace 'root\Microsoft\Windows\Storage' -ClassName MSFT_PhysicalDisk -OperationTimeoutSec 8 -ErrorAction Stop } catch {}
                $mediaMap = @{ 0='Unspecified'; 3='HDD'; 4='SSD'; 5='SCM' }
                $pick = $null
                if ($disks) {
                    $cand = $disks | Where-Object { [int]$_.BusType -ne 7 }
                    if (-not $cand) { $cand = $disks }
                    if ($sysNum) { $pick = $cand | Where-Object { [string]$_.DeviceId -eq $sysNum } | Select-Object -First 1 }
                    if (-not $pick) { $pick = $cand | Sort-Object Size -Descending | Select-Object -First 1 }
                }
                if (-not $pick) {
                    $wd = Get-CimInstance Win32_DiskDrive -OperationTimeoutSec 8 -ErrorAction SilentlyContinue |
                          Where-Object { $_.InterfaceType -ne 'USB' } | Sort-Object Size -Descending | Select-Object -First 1
                    if ($wd) { $g = [math]::Round($wd.Size / 1e9); return @{ Text = "$g GB / 種別不明"; Status = 'INFO' } }
                    return @{ Text = '取得不可'; Status = 'YELLOW' }
                }
                $sizeGB = [math]::Round($pick.Size / 1e9)
                $mt = $mediaMap[[int]$pick.MediaType]; if (-not $mt) { $mt = 'Unspecified' }
                if ($mt -eq 'Unspecified' -and [int]$pick.BusType -eq 17) { $mt = 'SSD' }
                return @{ Text = "$sizeGB GB / $mt"; Status = 'INFO' }
            }

            'License' {
                $os = Get-CimInstance Win32_OperatingSystem -OperationTimeoutSec 8 -ErrorAction Stop
                $isPro = ($os.Caption -match 'Pro')
                $act = '未取得'; $activated = $false
                try {
                    $lic = Get-CimInstance SoftwareLicensingProduct -OperationTimeoutSec 8 `
                            -Filter "ApplicationID='55c92734-d682-4d71-983e-d6ec3f16059f' AND PartialProductKey IS NOT NULL" -ErrorAction Stop
                    $l = $lic | Where-Object { $_.LicenseStatus -eq 1 } | Select-Object -First 1
                    if ($l) { $activated = $true; $act = '認証済み' } else { $act = '未認証' }
                } catch { $act = '認証状態取得失敗' }
                $text = "$($os.Caption) / $($os.OSArchitecture) / $act"
                if ($isPro -and $activated) { return @{ Text = $text; Status = 'WHITE' } }
                else { return @{ Text = $text + "（Proかつ認証が必要）"; Status = 'RED' } }
            }

            'Charge' {
                $bat = Get-CimInstance Win32_Battery -OperationTimeoutSec 8 -ErrorAction Stop | Select-Object -First 1
                if (-not $bat) { return @{ Text = 'バッテリー検出なし'; Status = 'YELLOW' } }
                $pct = [int]$bat.EstimatedChargeRemaining
                if ($pct -ge 50) { return @{ Text = "$pct %"; Status = 'WHITE' } }
                else { return @{ Text = "$pct %（50%未満）"; Status = 'YELLOW' } }
            }

            'BatteryHealth' {
                $cap = Invoke-WithTimeout {
                    $design=0.0; $full=0.0
                    try {
                        $s = Get-CimInstance -Namespace root\wmi -ClassName BatteryStaticData -ErrorAction Stop | Select-Object -First 1
                        $f = Get-CimInstance -Namespace root\wmi -ClassName BatteryFullChargedCapacity -ErrorAction Stop | Select-Object -First 1
                        $design=[double]$s.DesignedCapacity; $full=[double]$f.FullChargedCapacity
                    } catch {}
                    if ($design -le 0 -or $full -le 0) {
                        try {
                            $out = Join-Path $env:TEMP ('br_'+[guid]::NewGuid().ToString('N')+'.xml')
                            & powercfg /batteryreport /output $out /xml 2>$null | Out-Null
                            if (Test-Path $out) {
                                $xml = Get-Content -Raw -LiteralPath $out -ErrorAction Stop
                                Remove-Item -LiteralPath $out -ErrorAction SilentlyContinue
                                $dm=[regex]::Match($xml,'<DesignCapacity>(\d+)</DesignCapacity>')
                                $fm=[regex]::Match($xml,'<FullChargeCapacity>(\d+)</FullChargeCapacity>')
                                if ($dm.Success -and $fm.Success) { $design=[double]$dm.Groups[1].Value; $full=[double]$fm.Groups[1].Value }
                            }
                        } catch {}
                    }
                    [pscustomobject]@{ Design=$design; Full=$full }
                } 20
                if ($null -eq $cap -or $cap.Design -le 0 -or $cap.Full -le 0) { return @{ Text = '取得不可（要目視）'; Status = 'YELLOW' } }
                $health = [math]::Round(($cap.Full / $cap.Design) * 100)
                $text = "$health %（満充電 $([int]$cap.Full) / 設計 $([int]$cap.Design) mWh）"
                if ($health -ge 40) { return @{ Text = $text; Status = 'WHITE' } }
                else { return @{ Text = $text + "（40%未満）"; Status = 'RED' } }
            }

            'Camera' {
                $cams = Get-CimInstance Win32_PnPEntity -OperationTimeoutSec 8 -ErrorAction Stop | Where-Object {
                    $_.PNPClass -in @('Camera','Image') -or $_.Name -match 'camera|webcam|カメラ'
                }
                if ($cams) { return @{ Text = "検出: " + (($cams | Select-Object -First 1).Name) + " ／ アプリ起動"; Status = 'WHITE' } }
                else { return @{ Text = '検出なし'; Status = 'YELLOW' } }
            }

            'DeviceManager' {
                $bad = Get-CimInstance Win32_PnPEntity -OperationTimeoutSec 8 -ErrorAction Stop | Where-Object {
                    $_.ConfigManagerErrorCode -ne $null -and [int]$_.ConfigManagerErrorCode -ne 0 -and [int]$_.ConfigManagerErrorCode -ne 22
                }
                $n = @($bad).Count
                if ($n -eq 0) { return @{ Text = '注意マークなし（デバイス正常）'; Status = 'WHITE' } }
                $names = (@($bad) | Select-Object -First 3 | ForEach-Object { $_.Name }) -join '、'
                return @{ Text = "注意マークあり ${n}件: $names"; Status = 'RED' }
            }

            'WiFiNet' {
                $ifPresent = $false
                try {
                    $ada = Get-NetAdapter -ErrorAction Stop | Where-Object {
                        $_.InterfaceDescription -match 'Wireless|Wi-Fi|802\.11|WLAN' -or $_.Name -match 'Wi-Fi|Wireless|WLAN'
                    }
                    if ($ada) { $ifPresent = $true }
                } catch {}
                $names = Invoke-WithTimeout {
                    $ns=@()
                    try {
                        $net = (netsh wlan show networks 2>$null | Out-String)
                        foreach ($mm in [regex]::Matches($net,'(?m)^SSID\s+\d+\s*:\s*(.*)$')) { $x=$mm.Groups[1].Value.Trim(); if ($x){$ns+=$x} }
                        if ($net -match 'SSID') { $ns += '__IF__' }
                    } catch {}
                    ,$ns
                } 8
                if ($null -eq $names) { $names = @() }
                if ($names -contains '__IF__') { $ifPresent = $true }
                $uniq = @($names | Where-Object { $_ -ne '__IF__' } | Select-Object -Unique)
                $cnt = $uniq.Count
                if (-not $ifPresent) { return @{ Text = '無線LAN未搭載'; Status = 'YELLOW' } }
                if ($cnt -ge 1) {
                    $ex = (($uniq | Select-Object -First 3) -join ', ')
                    return @{ Text = "搭載・接続可能なWiFi ${cnt}件（例: $ex）"; Status = 'WHITE' }
                } else {
                    return @{ Text = '搭載あり／接続できるネットワークなし（AP圏外・OFF・故障の可能性）'; Status = 'RED' }
                }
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
                foreach ($r in $roots) {
                    try {
                        $fs = Get-ChildItem -LiteralPath $r -Recurse -File -Force -ErrorAction SilentlyContinue |
                              Where-Object { $exts -contains $_.Extension.ToLower() }
                        if ($fs) { $found += $fs }
                    } catch {}
                }
                $found = @($found)
                $cnt = $found.Count
                if ($cnt -eq 0) { return @{ Text = '画像・動画なし（クリーン）'; Status = 'WHITE' } }
                $del = 0; $fail = 0
                foreach ($f in $found) {
                    try { Remove-Item -LiteralPath $f.FullName -Force -ErrorAction Stop; $del++ } catch { $fail++; Log ("MediaFolder: del fail " + $f.FullName) }
                }
                $sample = (@($found | Select-Object -First 3 | ForEach-Object { $_.Name }) -join '、')
                $msg = "データ有り: ${cnt}件（例: $sample）→ 削除 ${del}件"
                if ($fail -gt 0) { $msg += " ／ 削除失敗 ${fail}件（要手動）" }
                return @{ Text = $msg; Status = 'RED' }
            }

            default { return @{ Text = '未対応'; Status = 'YELLOW' } }
        }
    }
    catch {
        Log ("Check [$type] EXCEPTION: " + $_.Exception.Message)
        return @{ Text = '取得できませんでした（要目視）'; Status = 'YELLOW' }
    }
}

# チェック項目（重いものは後ろ）
$Checks = @(
    @{ Key = 'CPU';                  Type = 'CPU' }
    @{ Key = 'メモリ';               Type = 'Memory' }
    @{ Key = 'SSD';                  Type = 'Disk' }
    @{ Key = 'ライセンス';           Type = 'License' }
    @{ Key = 'カメラ';               Type = 'Camera' }
    @{ Key = '充電';                 Type = 'Charge' }
    @{ Key = 'デバイスマネージャー'; Type = 'DeviceManager' }
    @{ Key = 'フォルダ確認(画像/動画)'; Type = 'MediaFolder' }
    @{ Key = '無線Wi-Fi';            Type = 'WiFiNet' }
    @{ Key = 'バッテリー健康度';     Type = 'BatteryHealth' }
)

function Set-RowColor2($row, $status) {
    switch ($status) {
        'WHITE'  { $bg = [System.Drawing.Color]::White;                       $fg = [System.Drawing.Color]::FromArgb(20, 110, 40) }
        'INFO'   { $bg = [System.Drawing.Color]::White;                       $fg = [System.Drawing.Color]::FromArgb(40, 40, 40) }
        'YELLOW' { $bg = [System.Drawing.Color]::FromArgb(255, 236, 179);     $fg = [System.Drawing.Color]::FromArgb(120, 80, 0) }
        'RED'    { $bg = [System.Drawing.Color]::FromArgb(255, 205, 210);     $fg = [System.Drawing.Color]::FromArgb(150, 20, 20) }
        'GRAY'   { $bg = [System.Drawing.Color]::FromArgb(238, 238, 238);     $fg = [System.Drawing.Color]::FromArgb(120, 120, 120) }
        default  { $bg = [System.Drawing.Color]::White;                       $fg = [System.Drawing.Color]::Black }
    }
    $row.DefaultCellStyle.BackColor = $bg; $row.DefaultCellStyle.ForeColor = $fg
    $row.DefaultCellStyle.SelectionBackColor = $bg; $row.DefaultCellStyle.SelectionForeColor = $fg
}

try {
    $form = New-Object System.Windows.Forms.Form
    $form.Text = $Title
    $form.StartPosition = 'CenterScreen'
    $form.Size = New-Object System.Drawing.Size(940, 780)
    $form.WindowState = [System.Windows.Forms.FormWindowState]::Maximized
    $form.BackColor = [System.Drawing.Color]::White
    $form.Font = New-Object System.Drawing.Font("Yu Gothic UI", 11)
    $form.TopMost = $true
    $form.Add_Shown({ $form.Activate() })

    # カメラ起動（許可自動＋最前面を約9秒譲る）
    $script:camYieldTimer = $null
    $launchCam = {
        try {
            $cs = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam'
            New-Item -Path $cs -Force -ErrorAction SilentlyContinue | Out-Null
            Set-ItemProperty -Path $cs -Name 'Value' -Value 'Allow' -ErrorAction SilentlyContinue
            New-Item -Path "$cs\NonPackaged" -Force -ErrorAction SilentlyContinue | Out-Null
            Set-ItemProperty -Path "$cs\NonPackaged" -Name 'Value' -Value 'Allow' -ErrorAction SilentlyContinue
            Set-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam' -Name 'Value' -Value 'Allow' -ErrorAction SilentlyContinue
        } catch {}
        try { Start-Process 'microsoft.windows.camera:' -ErrorAction Stop }
        catch { try { Start-Process explorer.exe 'shell:appsFolder\Microsoft.WindowsCamera_8wekyb3d8bbwe!App' -ErrorAction Stop } catch {} }
        try { $form.TopMost = $false } catch {}
        if ($script:camYieldTimer) { try { $script:camYieldTimer.Stop(); $script:camYieldTimer.Dispose() } catch {} }
        $script:camYieldTimer = New-Object System.Windows.Forms.Timer
        $script:camYieldTimer.Interval = 9000
        $script:camYieldTimer.Add_Tick({ try { $form.TopMost = $true; $form.Activate() } catch {}; $script:camYieldTimer.Stop() })
        $script:camYieldTimer.Start()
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
    $banner.Font = New-Object System.Drawing.Font("Yu Gothic UI", 20, [System.Drawing.FontStyle]::Bold)
    $banner.Text = "確認中… しばらくお待ちください"
    $banner.BackColor = [System.Drawing.Color]::FromArgb(66, 110, 180); $banner.ForeColor = [System.Drawing.Color]::White
    $root.Controls.Add($banner, 0, 0)

    $grid = New-Object System.Windows.Forms.DataGridView
    $grid.Dock = 'Fill'; $grid.AllowUserToAddRows = $false; $grid.AllowUserToDeleteRows = $false
    $grid.ReadOnly = $true; $grid.RowHeadersVisible = $false; $grid.AllowUserToResizeRows = $false
    $grid.MultiSelect = $false; $grid.AutoSizeColumnsMode = 'Fill'
    $grid.ColumnHeadersHeightSizeMode = 'DisableResizing'; $grid.ColumnHeadersHeight = 42
    $grid.GridColor = [System.Drawing.Color]::FromArgb(200, 200, 200)
    $grid.Font = New-Object System.Drawing.Font("Yu Gothic UI", 12)
    $grid.ColumnHeadersDefaultCellStyle.Font = New-Object System.Drawing.Font("Yu Gothic UI", 12, [System.Drawing.FontStyle]::Bold)
    $grid.ColumnCount = 3
    $grid.Columns[0].HeaderText = '項目'; $grid.Columns[1].HeaderText = '状態・値'; $grid.Columns[2].HeaderText = '判定'
    $grid.Columns[0].FillWeight = 42; $grid.Columns[1].FillWeight = 120; $grid.Columns[2].FillWeight = 34
    $root.Controls.Add($grid, 0, 1)

    foreach ($c in $Checks) {
        $idx = $grid.Rows.Add($c.Key, '確認中…', '…')
        Set-RowColor2 $grid.Rows[$idx] 'GRAY'
        $grid.Rows[$idx].DefaultCellStyle.Font = New-Object System.Drawing.Font("Yu Gothic UI", 12, [System.Drawing.FontStyle]::Bold)
        $grid.Rows[$idx].Height = 40
    }

    $note = New-Object System.Windows.Forms.Label
    $note.Dock = 'Fill'; $note.AutoSize = $false; $note.Height = 158
    $note.Padding = New-Object System.Windows.Forms.Padding(12, 8, 12, 8)
    $note.Font = New-Object System.Drawing.Font("Yu Gothic UI", 10)
    $note.ForeColor = [System.Drawing.Color]::FromArgb(70, 70, 70)
    $note.Text = @"
【判定】白＝OK ／ 黄＝要確認 ／ 赤＝NG（CPU・メモリ・SSDは参考情報）
【ライセンス】Pro かつ 認証済み＝白／それ以外＝赤。
【デバイスマネージャー】注意マーク(!)が1つでもあれば赤／無ければ白（無効化のみは除外）。
【無線Wi-Fi】搭載＋接続可能なネットワークあり＝白／未搭載＝黄／搭載だが接続可能なしの＝赤（周囲にWiFiがある場所で実施）。
【バッテリー健康度】40%以上＝白／未満＝赤。【充電】50%以上＝白／未満＝黄。
【フォルダ確認】デスクトップ/ドキュメント/ダウンロード/ピクチャ/ビデオ（＋パブリック）内の画像・動画を検査。有れば件数を表示して完全削除します（元に戻せません）。
"@
    $root.Controls.Add($note, 0, 2)

    $panel = New-Object System.Windows.Forms.Panel; $panel.Dock = 'Fill'
    $btn = New-Object System.Windows.Forms.Button
    $btn.Text = '閉じる (Esc)'; $btn.Width = 170; $btn.Height = 40; $btn.Dock = 'Right'
    $btn.Font = New-Object System.Drawing.Font("Yu Gothic UI", 11)
    $btn.Add_Click({ $form.Close() })
    $camBtn = New-Object System.Windows.Forms.Button
    $camBtn.Text = 'カメラ起動'; $camBtn.Width = 150; $camBtn.Height = 40; $camBtn.Dock = 'Left'
    $camBtn.Font = New-Object System.Drawing.Font("Yu Gothic UI", 11)
    $camBtn.Add_Click({ & $launchCam })
    $panel.Controls.Add($btn); $panel.Controls.Add($camBtn); $root.Controls.Add($panel, 0, 3)
    $form.CancelButton = $btn

    $script:idx = 0
    $script:reds = 0; $script:yellows = 0
    $script:timer = New-Object System.Windows.Forms.Timer
    $script:timer.Interval = 15
    $script:timer.Add_Tick({
        $script:timer.Stop()
        if ($script:idx -lt $Checks.Count) {
            $c = $Checks[$script:idx]
            $r = Check-Item $c.Type
            $row = $grid.Rows[$script:idx]
            $row.Cells[1].Value = $r.Text
            $judge = switch ($r.Status) { 'WHITE' { '○' } 'INFO' { '情報' } 'YELLOW' { '△ 要確認' } 'RED' { '× NG' } default { $r.Status } }
            $row.Cells[2].Value = $judge
            Set-RowColor2 $row $r.Status
            if ($r.Status -eq 'RED') { $script:reds++ }
            if ($r.Status -eq 'YELLOW') { $script:yellows++ }
            if ($c.Type -eq 'Camera' -and $r.Status -eq 'WHITE') { try { & $launchCam } catch {} }
            $script:idx++
            $grid.FirstDisplayedScrollingRowIndex = [Math]::Min($script:idx, $grid.Rows.Count - 1)
            $script:timer.Start()
        } else {
            if ($script:reds -gt 0) {
                $banner.Text = "NG　要確認（赤の項目があります）"
                $banner.BackColor = [System.Drawing.Color]::FromArgb(211, 47, 47); $banner.ForeColor = [System.Drawing.Color]::White
            } elseif ($script:yellows -gt 0) {
                $banner.Text = "要確認（黄色の項目があります）"
                $banner.BackColor = [System.Drawing.Color]::FromArgb(255, 193, 7); $banner.ForeColor = [System.Drawing.Color]::Black
            } else {
                $banner.Text = "OK　問題なし"
                $banner.BackColor = [System.Drawing.Color]::FromArgb(56, 142, 60); $banner.ForeColor = [System.Drawing.Color]::White
            }
            $form.AcceptButton = $btn
            try { $script:timer.Dispose() } catch {}
            Log 'collect: done'
        }
    })
    $form.Add_Shown({ $script:timer.Start() })

    [void]$form.ShowDialog()
}
catch {
    Log ("MAIN EXCEPTION: " + $_.Exception.Message + " | " + $_.ScriptStackTrace)
    try { [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "エラー") | Out-Null } catch {}
}
