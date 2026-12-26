# Shared helpers for the RFQ agent scripts. Dot-source it: . "$PSScriptRoot\common.ps1"
# ASCII only on purpose: Windows PowerShell 5.1 misreads non-ASCII in .ps1 files without a BOM.

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Repo = Split-Path $PSScriptRoot -Parent
$StateDir = Join-Path $Repo "state"
$IdsFile = Join-Path $StateDir "ids.json"
$ApiBase = "https://api.anthropic.com/v1"
$ApiVersion = "2026-10-21"
$BetaAgents = "managed-agents-2026-04-01"
$BetaMemory = "agent-memory-2026-07-22"

function Get-ApiKey {
    $k = $env:ANTHROPIC_API_KEY
    if (-not $k) { $k = [Environment]::GetEnvironmentVariable("ANTHROPIC_API_KEY", "User") }
    if (-not $k) {
        foreach ($f in @((Join-Path $Repo ".env"), (Join-Path (Split-Path $Repo -Parent) "AI-Implementer-Kit\.env"))) {
            if (Test-Path $f) {
                $line = Get-Content $f | Where-Object { $_ -match '^\s*ANTHROPIC_API_KEY\s*=\s*\S' } | Select-Object -First 1
                if ($line) { $k = ($line -split '=', 2)[1].Trim().Trim('"').Trim("'"); Write-Host "Using API key from $f"; break }
            }
        }
    }
    if (-not $k) {
        $secure = Read-Host "ANTHROPIC_API_KEY (input hidden)" -AsSecureString
        $k = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    }
    $env:ANTHROPIC_API_KEY = $k   # this process only, so a second script in the same window does not ask again
    return $k
}
$Key = Get-ApiKey

# 429 comes in two kinds (docs\place.md, section 4). With retry-after: too many requests this minute, so wait
# and try again. Without it: the monthly spend limit, and trying again does not help.
$Curl = Join-Path $env:SystemRoot "System32\curl.exe"   # not the one from Git: it cannot open files under a Hebrew folder name
$MaxAttempts = 3
$MaxWaitSeconds = 300
function Wait-Retry([int]$Code, [string]$RetryAfter, [int]$Attempt) {
    $sec = 0
    if ($Code -ne 429 -or $Attempt -ge $MaxAttempts -or -not [int]::TryParse($RetryAfter, [ref]$sec) -or $sec -gt $MaxWaitSeconds) { return $false }
    Write-Host "  429, waiting $sec s (attempt $Attempt of $MaxAttempts)" -ForegroundColor Yellow
    Start-Sleep -Seconds $sec
    return $true
}
function Get-ErrorHint([int]$Code, [string]$RetryAfter) {
    if ($Code -eq 401) { return " (the API key was rejected: deleted or wrong key?)" }
    if ($Code -eq 429 -and -not $RetryAfter) { return " (no retry-after: probably the monthly spend limit. Check Limits in the Console)" }
    if ($Code -eq 429) { return " (retry-after: $RetryAfter s)" }
    return ""
}

# Files go through curl.exe (multipart upload, binary download). The body lands in a .part file and gets
# its real name only after a full 2xx answer, so an error body is never saved as if it were the file.
function Invoke-Curl([string]$OutFile, [string]$What, [string[]]$CurlArgs) {
    $part = "$OutFile.part"; $head = "$OutFile.headers"
    try {
        for ($i = 1; ; $i++) {
            $code = [int](& $Curl -s -o $part -D $head -w "%{http_code}" -H "x-api-key: $Key" -H "anthropic-version: $ApiVersion" @CurlArgs)
            $exit = $LASTEXITCODE
            if ($exit -eq 0 -and $code -ge 200 -and $code -lt 300) { Move-Item -LiteralPath $part -Destination $OutFile -Force; return }
            $after = ""
            if (Test-Path -LiteralPath $head) {
                $line = Get-Content -LiteralPath $head | Where-Object { $_ -match "^retry-after:" } | Select-Object -Last 1
                if ($line) { $after = ($line -split ":", 2)[1].Trim() }
            }
            if ($exit -eq 0 -and (Wait-Retry $code $after $i)) { continue }
            $bodyText = if ($exit -eq 0 -and (Test-Path -LiteralPath $part)) { Read-Utf8 $part } else { "curl exit code $exit" }
            throw "$What failed: HTTP $code $bodyText$(Get-ErrorHint $code $after)"
        }
    }
    finally { foreach ($f in @($part, $head)) { if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force } } }
}
function Save-ApiFile([string]$FileId, [string]$OutFile) {
    Invoke-Curl $OutFile "Download of $(Split-Path $OutFile -Leaf)" @("-H", "anthropic-beta: $BetaAgents", "$ApiBase/files/$FileId/content")
}
function Send-ApiFile([string]$Path) {
    $answer = [System.IO.Path]::GetTempFileName()
    try {
        Invoke-Curl $answer "Upload of $(Split-Path $Path -Leaf)" @("-F", "file=@$Path", "$ApiBase/files")
        $file = Read-Utf8 $answer | ConvertFrom-Json
        if (-not $file.id) { throw "Upload of $(Split-Path $Path -Leaf) returned no file id" }
        return $file
    }
    finally { Remove-Item -LiteralPath $answer -Force -ErrorAction SilentlyContinue }
}

function Invoke-Api([string]$Method, [string]$Path, $Body = $null, [string]$Beta = $BetaAgents) {
    $headers = @{ "x-api-key" = $Key; "anthropic-version" = $ApiVersion; "anthropic-beta" = $Beta }
    $p = @{ Method = $Method; Uri = "$ApiBase$Path"; Headers = $headers; UseBasicParsing = $true }
    if ($null -ne $Body) {
        $json = if ($Body -is [string]) { $Body } else { $Body | ConvertTo-Json -Depth 20 }
        $p.Body = [System.Text.Encoding]::UTF8.GetBytes($json)
        $p.ContentType = "application/json; charset=utf-8"
    }
    for ($i = 1; ; $i++) {
      try { $r = Invoke-WebRequest @p; break }
      catch {
        $msg = $_.Exception.Message
        if ($_.Exception.Response) {
            $code = [int]$_.Exception.Response.StatusCode
            $after = [string]$_.Exception.Response.Headers["Retry-After"]
            $stream = $_.Exception.Response.GetResponseStream()
            if ($stream.CanSeek) { $stream.Position = 0 }   # Invoke-WebRequest already read it to the end
            $sr = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8)
            $bodyText = $sr.ReadToEnd()
            $_.Exception.Response.Close()
            if (Wait-Retry $code $after $i) { continue }
            $msg = "HTTP $code $bodyText$(Get-ErrorHint $code $after)"
        }
        throw "API $Method $Path failed: $msg"
      }
    }
    $t = [System.Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray())
    if ($t) { return $t | ConvertFrom-Json }
}

function Read-Utf8([string]$path) { [System.IO.File]::ReadAllText($path, [System.Text.Encoding]::UTF8) }
function Write-Utf8([string]$path, [string]$text) {
    $dir = Split-Path $path -Parent
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}
function Read-Template([string]$name) { Read-Utf8 (Join-Path $Repo "templates\$name") | ConvertFrom-Json }
function Step([string]$s) { Write-Host ""; Write-Host "== $s" -ForegroundColor Cyan }

function Get-Ids {
    if (Test-Path $IdsFile) { return Get-Content $IdsFile -Raw | ConvertFrom-Json }
    return [pscustomobject]@{}
}
function Save-Ids($ids) {
    if (-not (Test-Path $StateDir)) { New-Item -ItemType Directory -Force -Path $StateDir | Out-Null }
    $ids | ConvertTo-Json | Set-Content -Path $IdsFile -Encoding UTF8
}
function Set-Id($ids, [string]$name, $value) {
    if ($ids.PSObject.Properties[$name]) { $ids.$name = $value } else { $ids | Add-Member -NotePropertyName $name -NotePropertyValue $value }
}
