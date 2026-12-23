# Builds the PLC program and, with -Load, puts it into the local TwinCAT
# runtime and starts it. The engineering tool runs in the background.
#
#   .\twincat\build_and_load.ps1          only build and show errors
#   .\twincat\build_and_load.ps1 -Load    build, load and start

param([switch]$Load)

$ErrorActionPreference = 'Stop'
$solutionFile = Join-Path $PSScriptRoot 'CoolingPlant.sln'

# The Usermode Runtime counts as "TwinCAT OS", not as "TwinCAT RT".
$platform = 'TwinCAT OS (x64)'

# The tool refuses calls while it is busy, so each call is repeated until it answers.
function Invoke-Retry([scriptblock]$Action) {
    for ($i = 0; $i -lt 60; $i++) {
        try { & $Action | Out-Null; return }
        catch {
            if ($_.Exception.ToString() -notmatch '8001010A|80010001|rejected|busy') { throw }
            Start-Sleep -Seconds 1
        }
    }
    throw 'The engineering tool stayed busy'
}

$tool = New-Object -ComObject TcXaeShell.DTE.15.0
$failed = $false
try {
    Invoke-Retry { $tool.SuppressUI = $true }
    Invoke-Retry { $script:solution = $tool.Solution }
    Invoke-Retry { $solution.Open($solutionFile) }

    # The solution loads in the background. Wait until its platforms are there.
    $configs = $null
    for ($i = 0; $i -lt 60; $i++) {
        Invoke-Retry { $script:build = $solution.SolutionBuild }
        $configs = $build.SolutionConfigurations
        if ($configs.Count -gt 0) { break }
        Start-Sleep -Seconds 1
    }

    $found = $false
    for ($i = 1; $i -le $configs.Count; $i++) {
        $config = $configs.Item($i)
        if ($config.Name -eq 'Release' -and $config.PlatformName -eq $platform) {
            Invoke-Retry { $config.Activate() }
            $found = $true
        }
    }
    if (-not $found) { throw "The solution has no configuration for $platform" }

    Write-Output "Building for $platform"
    Invoke-Retry { $build.Build($true) }

    $errorList = $tool.ToolWindows.ErrorList.ErrorItems
    for ($i = 1; $i -le $errorList.Count; $i++) {
        $item = $errorList.Item($i)
        # Level 4 is an error, level 2 is a warning.
        if ($item.ErrorLevel -ge 2) {
            $kind = if ($item.ErrorLevel -eq 4) { 'ERROR' } else { 'warning' }
            Write-Output "$kind  $($item.FileName) line $($item.Line): $($item.Description)"
        }
        if ($item.ErrorLevel -eq 4) { $failed = $true }
    }
    if ($build.LastBuildInfo -ne 0) { $failed = $true }

    if ($failed) {
        Write-Output 'Build failed'
    }
    else {
        Write-Output 'Build OK'
        if ($Load) {
            Invoke-Retry { $script:project = $solution.Projects.Item(1) }
            Invoke-Retry { $script:system = $project.Object }
            Invoke-Retry { $script:plc = $system.LookupTreeItem('TIPC^CoolingPlc') }

            # The runtime starts the program by itself after every restart.
            Invoke-Retry { $plc.BootProjectAutostart = $true }
            Invoke-Retry { $plc.GenerateBootProject($true) }

            Write-Output "Loading into $($system.GetTargetNetId())"
            Invoke-Retry { $system.ActivateConfiguration() }
            Invoke-Retry { $system.StartRestartTwinCAT() }

            # Without a valid licence the runtime starts and drops back to config mode.
            Start-Sleep -Seconds 5
            if ($system.IsTwinCATStarted()) {
                Write-Output 'The PLC is in run mode'
            }
            else {
                Write-Output 'The runtime is not in run mode. Check the 7-day trial licence (SYSTEM > License).'
                $failed = $true
            }
        }
    }
}
finally {
    Invoke-Retry { $tool.Quit() }
}
if ($failed) { exit 1 }
