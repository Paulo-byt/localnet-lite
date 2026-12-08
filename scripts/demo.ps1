<#
.SYNOPSIS
  Localnet Lite demo for the Checkpoint 2 recording (Windows PowerShell 5.1 or 7).

.DESCRIPTION
  Lite (default): reset -> lnl doctor -> lnl up -> reference subnet (owner, miner,
  validator: registered, weights set) -> lnl warp two epochs ahead -> lnl why (the miner,
  then the validator) -> lnl top for about 15 s -> parity summary from the latest CI
  evidence -> lnl down.

  -Fork: a mainnet subnet on the laptop, offline: lnl fork load (a stored capture of mainnet
  subnet 64) -> lnl why on mainnet's own epoch (its top miner) -> lnl warp one tempo ahead
  -> lnl why on a mainnet validator, in Lite's epoch -> the mainnet accuracy result -> lnl
  down. No network needed.

  -Real: the same flow on the official localnet in a GitHub Codespace. lnl up --real, the
  Real-mode setup, the reference subnet, a live lnl parity run in place of lnl top (which
  shows the Lite chain), then lnl down --real. Needs gh with the codespace scope.

  Pauses for Enter between steps (-NoPause to run straight through; -WaitAfterUp N waits
  N seconds after `lnl up`, to rehearse a long pause at that prompt). Prints no personal
  paths: state lives in .\.lnl-demo, removed at the end. If a step fails, the demo says
  which one in one line, keeps the state and logs in .\.lnl-demo-failed-<time>, still
  stops everything, and exits 1.

.EXAMPLE
  .\scripts\demo.ps1
  .\scripts\demo.ps1 -Real
  .\scripts\demo.ps1 -Fork
#>
param([switch]$Real, [switch]$Fork, [switch]$NoPause, [int]$WaitAfterUp = 0)

$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"  # the miner's log must show "serving" as it happens
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:LNL_HOME = ".lnl-demo"
$mode = if ($Real) { "real" } elseif ($Fork) { "fork" } else { "lite" }
$forkFile = "tests/fixtures/mainnet/sn64.json.gz"  # a stored capture: no network needed
$step = 0
$title = ""
$miner = $null
$failed = $null

function Banner([string]$title) {
    $script:step++
    $script:title = $title
    Write-Host ""
    Write-Host ("=" * 78) -ForegroundColor DarkCyan
    Write-Host ("  {0}. {1}" -f $script:step, $title.ToUpper()) -ForegroundColor Cyan
    Write-Host ("=" * 78) -ForegroundColor DarkCyan
    Write-Host ""
}

function Pause-Step {
    if (-not $NoPause) { Read-Host "  [Enter] for the next step" | Out-Null }
}

function Lnl {
    & uv run lnl @args
    if ($LASTEXITCODE -ne 0) { throw "lnl $($args -join ' ') exited $LASTEXITCODE" }
}

function Py {
    & uv run python @args
    if ($LASTEXITCODE -ne 0) { throw "python $($args -join ' ') exited $LASTEXITCODE" }
}

function Stop-Miner {
    if ($script:miner -and -not $script:miner.HasExited) {
        taskkill /T /F /PID $script:miner.Id 2>$null | Out-Null
    }
    $script:miner = $null
}

function Show-CiParity {
    # The latest successful "Real mode and parity" run's reports; the committed live report
    # if gh can't reach GitHub.
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("lnl-demo-parity-" + [guid]::NewGuid().ToString("N"))
    $run = $null
    try {
        $run = gh run list --repo Paulo-byt/localnet-lite --workflow real-mode.yml --status success `
            --limit 1 --json databaseId,headSha,createdAt 2>$null | ConvertFrom-Json
    } catch { $run = $null }
    if ($run) {
        $id = $run[0].databaseId
        try { gh run download $id --repo Paulo-byt/localnet-lite -n parity-reports -D $tmp 2>$null | Out-Null } catch { }
    }
    $files = @(Get-ChildItem $tmp -Filter "parity-*.txt" -ErrorAction SilentlyContinue)
    if ($files.Count -gt 0) {
        Write-Host ("  Latest CI run against the official localnet: https://github.com/Paulo-byt/localnet-lite/actions/runs/{0}" -f $id)
        Write-Host ""
        # one line per scenario, then the compat check and the commit-reveal probes, each
        # with its result in plain words (scripts/parity_summary.py)
        & uv run python scripts/parity_summary.py $tmp |
            ForEach-Object { Write-Host ("  " + $_) -ForegroundColor White }
        Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    } else {
        Write-Host "  (GitHub not reachable: the committed live-codespace report)" -ForegroundColor DarkGray
        Select-String -Path "docs\evidence\parity_live_basic.txt" -Pattern "^Result:|^  - \d+ field" |
            ForEach-Object { Write-Host ("  " + $_.Line) -ForegroundColor White }
    }
}

try {
    Banner "Reset to a clean state"
    if (Test-Path .lnl-demo\real.json) { & uv run lnl down --real | Out-Null }
    & uv run lnl down | Out-Null
    Remove-Item -Recurse -Force .lnl-demo -ErrorAction SilentlyContinue
    Write-Host "  No chain running, no demo state. Mode: $mode"
    Pause-Step

    Banner "lnl doctor: can this laptop run it?"
    Lnl doctor
    Pause-Step

    if ($Fork) {
        Banner "lnl fork: mainnet subnet 64 on this laptop, offline"
        # 1 s blocks: the fork's own clock adds a block a second while the recording pauses,
        # so the stand-ins stay inside the activity cutoff for over an hour (fork_margin.py)
        Lnl fork load $forkFile --commit-reveal off --block-time 1
        # the capture's top miner and its best-staked validator, read from the file
        $picks = & uv run python -c "import gzip,json,sys; fx=json.loads(gzip.decompress(open(sys.argv[1],'rb').read())); inc=fx['mechs'][0]['outputs']['incentive']; st=fx['neurons']['alpha_stake']; pm=fx['outputs']['validator_permit']; print(max(range(len(inc)), key=inc.__getitem__), max((u for u in range(len(st)) if pm[u]), key=st.__getitem__))" $forkFile
        $miner_uid, $validator_uid = $picks -split " "
        Pause-Step

        Banner "lnl why: mainnet's own epoch, explained"
        Lnl why $miner_uid --netuid 64
        Pause-Step

        Banner "lnl warp: one tempo ahead (360 blocks), every block run"
        # stay inside the activity cutoff: stand-ins can't set weights, so a long warp would
        # turn them inactive (scripts/fork_margin.py reads the margin off the running chain)
        $margin = & uv run python scripts/fork_margin.py $forkFile 361 | ConvertFrom-Json
        Write-Host ("  " + $margin.line) -ForegroundColor DarkGray
        if ([int]$margin.warp -gt 0) { Lnl warp $margin.warp } else { Write-Host "  (no warp: the stand-ins are too close to the cutoff)" }
        Pause-Step

        Banner "lnl why: a mainnet validator, in Lite's epoch on the forked state"
        Lnl why $validator_uid --netuid 64
        Pause-Step

        Banner "Mainnet accuracy: every subnet's epoch replayed (stored captures)"
        & uv run python tools/mainnet_replay.py | Where-Object { $_ -and -not $_.StartsWith('|') } |
            ForEach-Object { Write-Host ("  " + ($_ -replace '\*\*', '')) -ForegroundColor White }
        Write-Host "  Every subnet: docs/evidence/mainnet_yuma.md"
        Pause-Step
        Banner "lnl down: stop everything"
        return
    }

    if ($Real) {
        Banner "lnl up --real: the official localnet in a GitHub Codespace"
        Lnl up --real
        $env:LNL_MODE = "real"
        if ($WaitAfterUp -gt 0) {
            Write-Host "  (waiting $WaitAfterUp s, as if paused at the prompt)" -ForegroundColor DarkGray
            Start-Sleep -Seconds $WaitAfterUp
        }
        Py -m localnet_lite.real_setup
    } else {
        Banner "lnl up: the Lite chain, ready in about a second"
        Lnl up
        $env:LNL_MODE = "lite"
    }
    Pause-Step

    Banner "The reference subnet: owner, miner, validator"
    Write-Host "  Owner creates and activates the subnet:" -ForegroundColor Yellow
    Py -m examples.reference_subnet.owner
    Write-Host ""
    Write-Host "  Miner registers and serves (in the background):" -ForegroundColor Yellow
    $log = Join-Path ".lnl-demo" "miner.log"
    New-Item -ItemType Directory -Force .lnl-demo | Out-Null
    $script:miner = Start-Process uv -ArgumentList "run", "python", "-m", "examples.reference_subnet.miner", "--port", "8091" `
        -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    $deadline = (Get-Date).AddSeconds(120)
    while ((Get-Date) -lt $deadline -and -not (Select-String -Path $log -Pattern "serving" -Quiet -ErrorAction SilentlyContinue)) {
        Start-Sleep -Milliseconds 500
    }
    Get-Content $log -ErrorAction SilentlyContinue | ForEach-Object { Write-Host ("  " + $_) }
    Write-Host ""
    Write-Host "  Validator queries the miner, scores it and sets weights:" -ForegroundColor Yellow
    Py -m examples.reference_subnet.validator --rounds 1
    Pause-Step

    if (-not $Real) {
        Banner "lnl warp: two epochs ahead, every block run"
        Lnl warp 25
        Pause-Step

        Banner "lnl why: why the miner and the validator got what they got"
        Lnl why 1
        Write-Host ""
        Lnl why 0
        Pause-Step
    }

    if ($Real) {
        Banner "lnl parity: the same scenario on Lite and on this codespace"
        & uv run lnl parity scenarios/basic.yaml
        Pause-Step
    } else {
        Banner "lnl top: the chain live for about 15 seconds"
        Lnl top --duration 15
        Pause-Step

        Banner "Parity with the official localnet (latest CI evidence)"
        Show-CiParity
        Pause-Step
    }

    Banner "lnl down: stop everything"
} catch {
    # One line, not a PowerShell error record: the Python side already printed what failed
    # and where its full log is.
    $failed = $_.Exception.Message
    Write-Host ""
    Write-Host ("  Step {0} ({1}) failed: {2}" -f $step, $title, $failed) -ForegroundColor Red
} finally {
    Stop-Miner
    if ($Real) { & uv run lnl down --real } else { & uv run lnl down }
    $downOk = ($LASTEXITCODE -eq 0)
    Remove-Item Env:LNL_MODE -ErrorAction SilentlyContinue
    if ($failed -and (Test-Path .lnl-demo)) {
        $kept = ".lnl-demo-failed-" + (Get-Date -Format "yyyyMMdd-HHmmss")
        Move-Item .lnl-demo $kept -ErrorAction SilentlyContinue
        Write-Host "  Logs kept in $kept (lnl-error.log, real-forward.log, miner.log)" -ForegroundColor Yellow
    } else {
        Remove-Item -Recurse -Force .lnl-demo -ErrorAction SilentlyContinue
    }
    Remove-Item Env:LNL_HOME -ErrorAction SilentlyContinue
    Write-Host ""
    if ($downOk) {
        Write-Host "  Done. Nothing left running." -ForegroundColor Green
    } else {
        # Never claim a clean stop we couldn't confirm (a codespace may still be running).
        Write-Host "  Couldn't confirm everything stopped (see the message above)." -ForegroundColor Yellow
        if ($Real) { Write-Host "  Check with: gh codespace list   Stop it with: uv run lnl down --real" -ForegroundColor Yellow }
        if (-not $failed) { $failed = "lnl down failed" }
    }
}
if ($failed) { exit 1 }
