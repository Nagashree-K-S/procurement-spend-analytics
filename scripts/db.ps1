<#
.SYNOPSIS
  Start, stop or check the project's own PostgreSQL server (port 5433, this folder only).
.EXAMPLE
  .\scripts\db.ps1 start
#>
param([Parameter(Mandatory)][ValidateSet('start', 'stop', 'status')][string]$Action)

$root = Split-Path $PSScriptRoot -Parent
$pgCtl = Join-Path $root '.tools\pgsql\bin\pg_ctl.exe'
$data = Join-Path $root '.pgdata'
if (-not (Test-Path $pgCtl) -or -not (Test-Path $data)) { throw 'Run .\scripts\setup.ps1 first.' }

& $pgCtl -D $data status | Out-Null
$running = $LASTEXITCODE -eq 0

switch ($Action) {
    'start' {
        if ($running) { 'PostgreSQL is already running on port 5433.'; return }
        # A separate hidden process, so the server does not hold this console open.
        $log = Join-Path $data 'server.log'
        Start-Process $pgCtl -WindowStyle Hidden -Wait:$false `
            -ArgumentList '-D', "`"$data`"", '-l', "`"$log`"", '-w', 'start'
        foreach ($i in 1..60) {
            Start-Sleep -Milliseconds 500
            & (Join-Path $root '.tools\pgsql\bin\pg_isready.exe') -h localhost -p 5433 -q
            if ($LASTEXITCODE -eq 0) { 'PostgreSQL started on port 5433.'; return }
        }
        throw "PostgreSQL did not start. See $log"
    }
    'stop' {
        if (-not $running) { 'PostgreSQL is not running.'; return }
        & $pgCtl -D $data -m fast -w stop
    }
    'status' { if ($running) { 'Running on port 5433.' } else { 'Stopped.' } }
}
