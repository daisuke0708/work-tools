<#
.SYNOPSIS
  work-tools 自動更新 本体
.DESCRIPTION
  GitHub の非公開リポジトリ daisuke0708/work-tools から最新版を取得し、
  デスクトップ上の既存ツールフォルダへ同期します。
  - 認証は Git Credential Manager に任せます（トークンは埋め込みません）。
  - 設定ファイル・データファイルは上書きしません（sync-map.json の除外リスト）。
  - 上書き前にバックアップを取り、コピーは一時ファイル経由で行います。
    使用中でコピーできない場合は壊さずに飛ばし、次回に回します。
  - -Quiet を付けると画面に出さず、ログファイルにだけ残します（自動実行用）。
#>
param(
    [switch]$Quiet,
    [switch]$DryRun,
    [string]$MapPath
)

$ErrorActionPreference = 'Stop'

# ---- ログ ----
$script:LogDir = Join-Path $env:LOCALAPPDATA 'work-tools-updater'
if (-not (Test-Path $script:LogDir)) { New-Item -ItemType Directory -Path $script:LogDir -Force | Out-Null }
$script:LogFile = Join-Path $script:LogDir 'update.log'

function Write-Log {
    param([string]$Message, [string]$Level = 'INFO')
    $line = '{0} [{1}] {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Level, $Message
    try { Add-Content -Path $script:LogFile -Value $line -Encoding UTF8 } catch { }
    if (-not $Quiet) { Write-Host $Message }
}

# ---- 同時実行防止 ----
$mutex = New-Object System.Threading.Mutex($false, 'work-tools-updater')
if (-not $mutex.WaitOne(0)) {
    Write-Log '別の更新が実行中のため、今回は終了します。'
    exit 0
}

try {
    # ---- 設定（sync-map.json）読み込み ----
    $mapPathExplicit = [bool]$MapPath
    if (-not $MapPath) {
        $here = Split-Path -Parent $MyInvocation.MyCommand.Path
        $MapPath = Join-Path $here 'sync-map.json'
    }
    if (-not (Test-Path $MapPath)) { throw "設定ファイルが見つかりません: $MapPath" }
    $map = Get-Content -Path $MapPath -Raw -Encoding UTF8 | ConvertFrom-Json

    $desktop = [Environment]::GetFolderPath('Desktop')
    function Expand-Tokens([string]$p) {
        $p = $p.Replace('%DESKTOP%', $desktop)
        $p = [Environment]::ExpandEnvironmentVariables($p)
        return $p
    }
    $repoDir   = Expand-Tokens $map.repoDir
    $backupDir = Expand-Tokens $map.backupDir
    $repoUrl   = $map.repoUrl

    # ---- Git の確認 ----
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) {
        Write-Log 'Git が入っていません。次のコマンドで導入できます（管理者権限が要る場合があります）。' 'ERROR'
        Write-Log '  winget install --id Git.Git -e --source winget' 'ERROR'
        Write-Log '導入後、もう一度実行してください。' 'ERROR'
        exit 1
    }

    # ---- 取得（初回 clone / 2回目以降 pull --ff-only）----
    if (-not (Test-Path (Join-Path $repoDir '.git'))) {
        Write-Log "初回のため、リポジトリを取得します: $repoUrl"
        Write-Log 'GitHub のログイン画面が出たら、ブラウザでログインしてください（初回だけです）。'
        & git clone $repoUrl $repoDir
        if ($LASTEXITCODE -ne 0) { throw 'リポジトリの取得（clone）に失敗しました。ログインとネットワークを確認してください。' }
    } else {
        $dirty = & git -C $repoDir status --porcelain
        if ($dirty) {
            Write-Log 'リポジトリ内にローカル変更があるため、安全のため更新を止めました。' 'WARN'
            Write-Log "場所: $repoDir （変更を戻すか、担当者に確認してください）" 'WARN'
            exit 1
        }
        & git -C $repoDir pull --ff-only
        if ($LASTEXITCODE -ne 0) {
            Write-Log '最新版の取得（pull）に失敗しました。ネットワークとログイン状態を確認してください。次回また試します。' 'ERROR'
            exit 1
        }
    }

    # ---- 最新の sync-map.json を読み直す ----
    # clone/pull で sync-map.json が更新された場合、その回から反映する。
    # -MapPath が明示指定された場合は指定を優先し、読み直さない。
    # repoDir / repoUrl は元の値のまま変えない（取得済みリポジトリを指し続けるため）。
    if (-not $mapPathExplicit) {
        $repoMapPath = Join-Path $repoDir 'updater\sync-map.json'
        if (Test-Path $repoMapPath) {
            try {
                $newMap = Get-Content -Path $repoMapPath -Raw -Encoding UTF8 | ConvertFrom-Json
                if (-not $newMap.targets) { throw 'targets がありません' }
                $map = $newMap
                if ($map.backupDir) { $backupDir = Expand-Tokens $map.backupDir }
                Write-Log "最新の sync-map.json を読み直しました: $repoMapPath"
            } catch {
                Write-Log "最新の sync-map.json を読み直せなかったため、元の設定で続けます: $($_.Exception.Message)" 'WARN'
            }
        }
    }

    # ---- 除外判定 ----
    function Test-Excluded([string]$fileName, [string]$relativePath) {
        if ($map.excludeNames -contains $fileName) { return $true }
        foreach ($pat in $map.excludePatterns) {
            if ($fileName -like $pat) { return $true }
        }
        $parts = $relativePath -split '[\\/]'
        foreach ($part in $parts) {
            if ($map.excludeDirs -contains $part) { return $true }
        }
        return $false
    }

    # ---- コピー先の決定 ----
    # 候補が複数存在する場合は全て返す。Chrome拡張のように、実際に
    # 読み込まれているフォルダが先頭候補とは限らないため、先頭だけを
    # 更新すると「更新済みなのに旧版のまま」になる（2026-12-23確認）。
    function Find-Destinations($target) {
        $existing = @()
        foreach ($cand in $target.destCandidates) {
            $p = Expand-Tokens $cand
            if ((Test-Path $p) -and ($existing -notcontains $p)) {
                $existing += $p
            }
        }
        if ($existing.Count -gt 0) { return $existing }
        # デスクトップ内を同名で探す（深さ3まで）
        $name = Split-Path $target.source -Leaf
        $found = @()
        try {
            if ($target.type -eq 'directory') {
                $found = @(Get-ChildItem -Path $desktop -Directory -Recurse -Depth 3 -ErrorAction SilentlyContinue |
                    Where-Object { $_.Name -eq $name } | ForEach-Object { $_.FullName })
            } else {
                $found = @(Get-ChildItem -Path $desktop -File -Recurse -Depth 3 -ErrorAction SilentlyContinue |
                    Where-Object { $_.Name -eq $name } | ForEach-Object { $_.FullName })
            }
        } catch { }
        # リポジトリ内は候補から外す
        $found = @($found | Where-Object { -not $_.StartsWith($repoDir, [StringComparison]::OrdinalIgnoreCase) })
        if ($found.Count -eq 1) { return $found[0] }
        if ($found.Count -gt 1) {
            Write-Log "コピー先の候補が複数あるため、勝手に決めずに飛ばします: $($target.source)" 'WARN'
            foreach ($f in $found) { Write-Log "  候補: $f" 'WARN' }
            return $null
        }
        return $null
    }

    # ---- 安全なコピー（バックアップ＋一時ファイル経由）----
    $script:stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $script:updated = @()
    $script:skipped = @()

    function Copy-Safe([string]$src, [string]$dst, [string]$label) {
        if (Test-Path $dst) {
            $srcHash = (Get-FileHash -Path $src -Algorithm SHA256).Hash
            $dstHash = (Get-FileHash -Path $dst -Algorithm SHA256).Hash
            if ($srcHash -eq $dstHash) { return }  # 変更なし
            if (-not $DryRun) {
                $rel = $dst -replace '^[A-Za-z]:\\', ''
                $backupPath = Join-Path (Join-Path $backupDir $script:stamp) $rel
                $backupFolder = Split-Path -Parent $backupPath
                if (-not (Test-Path $backupFolder)) { New-Item -ItemType Directory -Path $backupFolder -Force | Out-Null }
                Copy-Item -Path $dst -Destination $backupPath -Force
            }
        }
        if ($DryRun) {
            $script:updated += "$label （確認のみ）"
            return
        }
        $dstFolder = Split-Path -Parent $dst
        if (-not (Test-Path $dstFolder)) { New-Item -ItemType Directory -Path $dstFolder -Force | Out-Null }
        $tmp = Join-Path $dstFolder ('.update-tmp-' + [guid]::NewGuid().ToString('N'))
        try {
            Copy-Item -Path $src -Destination $tmp -Force
            # 使用中で置き換えられない場合は例外→次回に回す
            Move-Item -Path $tmp -Destination $dst -Force
            $script:updated += $label
        } catch {
            if (Test-Path $tmp) { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
            $script:skipped += "$label （使用中などのため今回は見送り、次回に回します）"
            Write-Log "コピーできませんでした（次回に回します）: $label" 'WARN'
        }
    }

    # ---- 同期 ----
    foreach ($target in $map.targets) {
        $srcPath = Join-Path $repoDir ($target.source -replace '/', '\')
        if (-not (Test-Path $srcPath)) {
            Write-Log "リポジトリ内に見つかりません: $($target.source)" 'WARN'
            continue
        }
        $dstPaths = @(Find-Destinations $target | Where-Object { $_ })
        if ($dstPaths.Count -eq 0) {
            Write-Log "コピー先が見つかりません: $($target.source)" 'WARN'
            Write-Log "  リポジトリ内のものをそのまま使えます: $srcPath" 'WARN'
            continue
        }
        foreach ($dstPath in $dstPaths) {
            if ($target.type -eq 'directory') {
                $files = Get-ChildItem -Path $srcPath -File -Recurse
                foreach ($f in $files) {
                    $rel = $f.FullName.Substring($srcPath.Length).TrimStart('\')
                    if (Test-Excluded $f.Name $rel) {
                        Write-Log "除外（設定・データ保護）: $($target.source)/$rel"
                        continue
                    }
                    Copy-Safe $f.FullName (Join-Path $dstPath $rel) "$($target.source)/$rel -> $dstPath\$rel"
                }
            } else {
                $name = Split-Path $srcPath -Leaf
                if (Test-Excluded $name $name) {
                    Write-Log "除外（設定・データ保護）: $($target.source)"
                    continue
                }
                Copy-Safe $srcPath $dstPath "$($target.source) -> $dstPath"
            }
        }
    }

    # ---- 結果 ----
    if ($script:updated.Count -eq 0 -and $script:skipped.Count -eq 0) {
        Write-Log '最新です。更新はありませんでした。'
    } else {
        if ($script:updated.Count -gt 0) {
            Write-Log "更新しました（$($script:updated.Count) 件）:"
            foreach ($u in $script:updated) { Write-Log "  $u" }
            Write-Log "上書き前のバックアップ: $(Join-Path $backupDir $script:stamp)"
        }
        if ($script:skipped.Count -gt 0) {
            Write-Log "見送り（$($script:skipped.Count) 件、次回に回します）:" 'WARN'
            foreach ($s in $script:skipped) { Write-Log "  $s" 'WARN' }
        }
    }
    exit 0
}
catch {
    Write-Log "エラー: $($_.Exception.Message)" 'ERROR'
    Write-Log '作業はそのまま続けられます。次回の自動更新でまた試します。' 'ERROR'
    exit 1
}
finally {
    try { $mutex.ReleaseMutex() } catch { }
    $mutex.Dispose()
}
