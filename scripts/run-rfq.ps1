# One RFQ -> one session. Uploads the RFQ folder, runs the agent with both memory stores,
# waits, then saves the agent's messages, output files, cost, and a snapshot of quote-history.
# Usage:  powershell -ExecutionPolicy Bypass -File .\scripts\run-rfq.ps1 -RfqDir .\demo\rfq-001
# Collect an existing session again (no new session, no new cost): add -ResumeSessionId sesn_...
param(
    [Parameter(Mandatory = $true)][string]$RfqDir,
    [string]$ResumeSessionId = "",
    [string]$BudgetCents = "500",
    [int]$TimeoutMinutes = 40,
    # For sessions started elsewhere (e.g. by the Make scenario): which history store to snapshot,
    # and a label for the run folder name (runs\<rfq>-<label>-v<N>-<time>).
    [string]$HistoryStoreId = "",
    [string]$RunLabel = ""
)
. "$PSScriptRoot\common.ps1"
$ids = Get-Ids
if (-not $ids.agent_id -or -not $ids.history_store_id) { throw "Run scripts\setup-rfq-agent.ps1 first." }
if ($HistoryStoreId) { $ids.history_store_id = $HistoryStoreId }

# Which instructions generation the agent runs. A fresh setup creates version 1 of the agent
# from the v3 templates, so the agent version alone is not enough.
$gen = if ($ids.instructions) { [int]$ids.instructions } else { [int]$ids.agent_version }
$RfqDir = (Resolve-Path $RfqDir).Path
$name = Split-Path $RfqDir -Leaf
$label = if ($RunLabel) { "-" + $RunLabel } else { "" }
$RunDir = Join-Path $Repo ("runs\" + $name + $label + "-v" + $ids.agent_version + "-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -ItemType Directory -Force -Path $RunDir | Out-Null

if ($ResumeSessionId) {
    $sid = $ResumeSessionId
    Write-Host "Resuming session $sid (nothing new is created)"
} else {
# 1. Upload the request itself: the email and the drawings. expected.json and facts.reference.json
#    are the answer key for scripts\eval_run.py and must never reach the agent.
Step "Uploading $name"
$resources = @()
foreach ($f in (Get-ChildItem $RfqDir -File | Where-Object { $_.Extension -in @(".txt", ".pdf", ".png") })) {
    $up = & curl.exe -s "$ApiBase/files" -H "x-api-key: $Key" -H "anthropic-version: $ApiVersion" -F "file=@$($f.FullName)"
    $file = $up | ConvertFrom-Json
    if (-not $file.id) { throw "Upload failed for $($f.Name): $up" }
    $resources += [pscustomobject]@{ type = "file"; file_id = $file.id; mount_path = "/rfq/$($f.Name)" }
    Write-Host "  $($f.Name) -> $($file.id)"
}
# Version 3+: the deterministic price calculator, the result schema and a facts example, mounted read-only at /tools/
if ($gen -ge 3) {
    foreach ($t in @((Join-Path $Repo "scripts\price_calc.py"), (Join-Path $Repo "templates\result.schema.json"), (Join-Path $Repo "scripts\tools\facts-example.json"))) {
        $up = & curl.exe -s "$ApiBase/files" -H "x-api-key: $Key" -H "anthropic-version: $ApiVersion" -F "file=@$t"
        $file = $up | ConvertFrom-Json
        if (-not $file.id) { throw "Upload failed for $t : $up" }
        $resources += [pscustomobject]@{ type = "file"; file_id = $file.id; mount_path = "/tools/$(Split-Path $t -Leaf)" }
        Write-Host "  tools/$(Split-Path $t -Leaf) -> $($file.id)"
    }
}

# 2. Session: agent (pinned version) + environment + files + both memory stores + budget + outcome
Step "Starting session (budget $([double]$BudgetCents / 100) USD)"
# Each agent version keeps the rubric it was run with: v1 and v2 have frozen copies, v3 and later use the current template.
$tpl = switch ($gen) { 1 { "session-rfq.v1.json" } 2 { "session-rfq.v2.json" } default { "session-rfq.json" } }
Write-Host "Agent version $($ids.agent_version), instructions v$gen, session template $tpl"
$s = Read-Template $tpl
$s.agent.id = $ids.agent_id
$s.agent.version = [int]$ids.agent_version
$s.environment_id = $ids.environment_id
$s.title = "RFQ $name"
$s.resources[0].memory_store_id = $ids.pricing_store_id
$s.resources[1].memory_store_id = $ids.history_store_id
$s.resources = @($s.resources) + $resources
$s.budget.max_list_cost.amount = $BudgetCents
$session = Invoke-Api POST "/sessions" $s
$sid = $session.id
Write-Host "Session: $sid  (watch it live in the Console: Sessions)"
}

# 3. Wait until the session is no longer running
$t0 = Get-Date; $deadline = $t0.AddMinutes($TimeoutMinutes)
do {
    Start-Sleep -Seconds 15
    try { $st = Invoke-Api GET "/sessions/$sid" }
    catch {
        Write-Host "The session keeps running and costing money. Collect it later with:" -ForegroundColor Yellow
        Write-Host "  .\scripts\run-rfq.ps1 -RfqDir `"$RfqDir`" -ResumeSessionId $sid" -ForegroundColor Yellow
        throw
    }
    Write-Host ("  {0,4}s  status={1}" -f [int]((Get-Date) - $t0).TotalSeconds, $st.status)
} while (($st.status -eq "running" -or $st.status -eq "rescheduling") -and (Get-Date) -lt $deadline)
$elapsed = [int]((Get-Date) - $t0).TotalSeconds

# 4. Agent messages and errors
Step "Collecting results"
$all = @(); $page = $null
do {
    $path = "/sessions/$sid/events"; if ($page) { $path += "?page=$page" }
    $r = Invoke-Api GET $path; $all += $r.data; $page = $r.next_page
} while ($page)
$msgs = $all | Where-Object { $_.type -eq "agent.message" } | ForEach-Object { ($_.content | Where-Object { $_.type -eq "text" } | ForEach-Object { $_.text }) -join "`n" }
Write-Utf8 (Join-Path $RunDir "agent-messages.md") ($msgs -join "`n`n---`n`n")
$tools = $all | Where-Object { $_.type -eq "agent.tool_use" } | ForEach-Object { $_.name }
$errs = $all | Where-Object { $_.type -eq "session.error" }
if ($errs) { Write-Utf8 (Join-Path $RunDir "session-errors.json") ($errs | ConvertTo-Json -Depth 8); Write-Host "Session errors saved" -ForegroundColor Yellow }

# 5. Output files (short indexing lag after idle)
$outs = $null
for ($i = 0; $i -lt 5 -and -not $outs; $i++) { Start-Sleep -Seconds 3; $outs = (Invoke-Api GET "/files?scope_id=$sid").data }
$outDir = Join-Path $RunDir "outputs"; New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$inputNames = @(Get-ChildItem $RfqDir -File | ForEach-Object { $_.Name }) + @("price_calc.py", "result.schema.json", "facts-example.json")
foreach ($f in $outs) {
    if ($inputNames -contains $f.filename) { continue }   # uploaded inputs are listed too, but cannot be downloaded
    & curl.exe -s -o (Join-Path $outDir $f.filename) "$ApiBase/files/$($f.id)/content" -H "x-api-key: $Key" -H "anthropic-version: $ApiVersion" -H "anthropic-beta: $BetaAgents"
    Write-Host "Downloaded: $($f.filename)"
}

# 5b. HTML outputs -> PDF with the local Chrome (Hebrew RTL renders correctly there)
$chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe", "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
foreach ($h in Get-ChildItem $outDir -Filter *.html -ErrorAction SilentlyContinue) {
    if (-not $chrome) { Write-Host "Chrome not found; skipped PDF for $($h.Name)" -ForegroundColor Yellow; break }
    $pdf = [System.IO.Path]::ChangeExtension($h.FullName, ".pdf")
    $uri = ([System.Uri]$h.FullName).AbsoluteUri
    # Chrome writes harmless warnings to stderr; under ErrorActionPreference=Stop, PowerShell 5.1 treats them as errors.
    $prevPref = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $chrome --headless=new --disable-gpu --no-pdf-header-footer "--print-to-pdf=$pdf" $uri 2>&1 | Out-Null
    $ErrorActionPreference = $prevPref
    if (Test-Path $pdf) { Write-Host "PDF: $([System.IO.Path]::GetFileName($pdf))" }
}

# 5c. Page count of the owner brief (the rubric allows two A4 pages)
$briefPages = $null
foreach ($p in Get-ChildItem $outDir -Filter "owner-brief-*.pdf" -ErrorAction SilentlyContinue) {
    $raw = [System.Text.Encoding]::GetEncoding(28591).GetString([System.IO.File]::ReadAllBytes($p.FullName))
    $briefPages = ([regex]::Matches($raw, "/Type\s*/Page[^s]")).Count
    $color = if ($briefPages -le 2) { "Green" } else { "Yellow" }
    Write-Host "Owner brief: $briefPages page(s)" -ForegroundColor $color
}

# 5d. Final status, written by the pipeline and not by the agent: the agent updates the log
# before the grader has finished, so its own status line cannot know the result.
$st = Invoke-Api GET "/sessions/$sid"
$grade = $null; if ($st.outcome_evaluations) { $grade = ($st.outcome_evaluations | Select-Object -Last 1).result }
$labels = Read-Template "status-labels.json"
$quoteNo = $null
foreach ($f in Get-ChildItem $outDir -File) { if ($f.Name -match "(Q-\d{4}-\d{4})") { $quoteNo = $Matches[1]; break } }
if ($quoteNo) {
    $label = if ($grade -eq "satisfied") { $labels.satisfied } elseif ($grade) { $labels.failed } else { $labels.none }
    $text = "# $($labels.title) $quoteNo`n`n- $label`n- $($labels.grader): $grade`n- $($labels.session): $sid`n- $($labels.date): $(Get-Date -Format 'dd.MM.yyyy HH:mm')`n- $($labels.source)`n"
    try {
        Invoke-Api POST "/memory_stores/$($ids.history_store_id)/memories" @{ path = "/quotes/status/$quoteNo.md"; content = $text } $BetaMemory | Out-Null
        Write-Host "Status written: /quotes/status/$quoteNo.md ($grade)"
    } catch { Write-Host "Could not write the status file: $_" -ForegroundColor Yellow }
} else { Write-Host "No quote number in the outputs; status file not written" -ForegroundColor Yellow }

# 6. Snapshot of quote-history after the run (shows what the agent wrote to memory)
Step "Snapshot of quote-history"
$memDir = Join-Path $RunDir "memory-after"
$page = $null
do {
    $path = "/memory_stores/$($ids.history_store_id)/memories?path_prefix=/&view=full"; if ($page) { $path += "&page=$page" }
    $r = Invoke-Api GET $path $null $BetaMemory
    foreach ($m in $r.data) {
        if ($m.type -eq "memory") { Write-Utf8 (Join-Path $memDir ($m.path.TrimStart("/").Replace("/", "\"))) $m.content; Write-Host "  $($m.path)" }
    }
    $page = $r.next_page
} while ($page)

# 7. Summary
$st = Invoke-Api GET "/sessions/$sid"
$summary = [pscustomobject]@{
    rfq = $name; session_id = $sid; agent_version = $ids.agent_version; instructions_version = $gen
    status = $st.status; stop_reason = $st.stop_reason; wall_seconds = $elapsed
    usage = $st.usage; outcome_evaluations = $st.outcome_evaluations; owner_brief_pages = $briefPages; quote_number = $quoteNo
    tool_calls = ($tools | Group-Object | ForEach-Object { [pscustomobject]@{ tool = $_.Name; count = $_.Count } })
    output_files = @($outs | ForEach-Object { $_.filename })
}
Write-Utf8 (Join-Path $RunDir "run-summary.json") ($summary | ConvertTo-Json -Depth 10)
Step "Done"
Write-Host "Status: $($st.status)   Wall time: $elapsed s"
if ($st.usage.list_cost) { Write-Host ("List cost: {0:N2} {1}" -f ([double]$st.usage.list_cost.amount / 100), $st.usage.list_cost.currency) }
Write-Host "Results: $RunDir"

# 8. Offline check against demo\<rfq>\expected.json (no API, no cost)
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py -and (Test-Path (Join-Path $RfqDir "expected.json"))) {
    Step "Offline evaluation"
    $prevPref = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & python (Join-Path $Repo "scripts\eval_run.py") $RunDir
    $ErrorActionPreference = $prevPref
}
