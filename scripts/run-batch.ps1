# Repeatability batch: every demo RFQ, N times, each repetition on its own fresh quote-history store,
# then the offline evaluation and docs\eval-report.md. This is the run that answers "is the price stable"
# and "does it hold on more than two requests". It costs money, so it asks before it starts.
# Usage:  powershell -ExecutionPolicy Bypass -File .\scripts\run-batch.ps1 -Repeats 3
#         add -Rfqs rfq-003,rfq-004 to run a subset (rfq-002 needs rfq-001 before it in the same repetition)
# ASCII only on purpose (Windows PowerShell 5.1).
param(
    [int]$Repeats = 3,
    [string[]]$Rfqs = @("rfq-001", "rfq-002", "rfq-003", "rfq-004", "rfq-005"),
    [double]$UsdPerRunHigh = 2.84,   # highest cost of a saved run (runs\*\run-summary.json; test_api_errors.py checks it)
    [switch]$Yes
)
. "$PSScriptRoot\common.ps1"
$ids = Get-Ids
$gen = if ($ids.instructions) { [int]$ids.instructions } else { [int]$ids.agent_version }
if ($gen -lt 3) { throw "Agent runs instructions v$gen. Run scripts\upgrade-agent.ps1 first (pushes v3 and adds times.md)." }
if ($Rfqs -contains "rfq-002" -and -not ($Rfqs -contains "rfq-001")) { throw "rfq-002 continues rfq-001 (memory test). Include rfq-001." }

$n = $Repeats * $Rfqs.Count
$high = [math]::Round($n * $UsdPerRunHigh, 2)
Step "Batch plan"
Write-Host "  $($Rfqs.Count) requests x $Repeats repetitions = $n sessions"
Write-Host "  Estimated cost: up to about $high USD (at $UsdPerRunHigh USD per session). Each session also has its own budget cap."
if (-not $Yes) {
    $answer = Read-Host "Type yes to start"
    if ($answer -ne "yes") { Write-Host "Not started."; exit 0 }
}

function New-HistoryStore([string]$label) {
    $tpl = Read-Template "store-quote-history.json"
    $tpl.name = "$($tpl.name) ($label)"
    $m = Invoke-Api POST "/memory_stores" $tpl $BetaMemory
    $root = Join-Path $Repo "seed\history"
    Get-ChildItem $root -Recurse -File | ForEach-Object {
        $rel = "/" + $_.FullName.Substring($root.Length + 1).Replace("\", "/")
        Invoke-Api POST "/memory_stores/$($m.id)/memories" @{ path = $rel; content = (Read-Utf8 $_.FullName) } $BetaMemory | Out-Null
    }
    return $m.id
}

$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$runDirs = @()
for ($r = 1; $r -le $Repeats; $r++) {
    $store = New-HistoryStore "batch $stamp rep $r"
    Step "Repetition $r of $Repeats (history store $store)"
    foreach ($rfq in $Rfqs) {
        & "$PSScriptRoot\run-rfq.ps1" -RfqDir (Join-Path $Repo "demo\$rfq") -HistoryStoreId $store -RunLabel "b$stamp-r$r"
        $runDirs += (Get-ChildItem (Join-Path $Repo "runs") -Directory -Filter "$rfq-b$stamp-r$r-*" | Sort-Object Name | Select-Object -Last 1).FullName
    }
}

Step "Offline evaluation of the batch"
$prevPref = $ErrorActionPreference; $ErrorActionPreference = "Continue"
& python (Join-Path $Repo "scripts\eval_run.py") @runDirs --report "docs\eval-report-batch-$stamp.md"
$ErrorActionPreference = $prevPref
Write-Host "Report: docs\eval-report-batch-$stamp.md"
