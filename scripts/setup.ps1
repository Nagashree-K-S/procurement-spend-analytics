<#
.SYNOPSIS
  One-time setup. Puts Python and PostgreSQL inside this project folder.
.DESCRIPTION
  Needs no admin rights and installs no Windows service. Everything lands in .tools, .venv and
  .pgdata, so deleting those folders removes it all. Safe to run again: finished steps are skipped.
#>
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with a progress bar
$root = Split-Path $PSScriptRoot -Parent
$tools = Join-Path $root '.tools'
$downloads = Join-Path $tools 'dl'
$pgBin = Join-Path $tools 'pgsql\bin'
$data = Join-Path $root '.pgdata'
$envFile = Join-Path $root '.env'
$pgVersion = '17.12-4'
New-Item -ItemType Directory -Force $downloads | Out-Null

function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit code $LASTEXITCODE" }
}

function New-Password {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

# 1. uv (Python manager)
$uv = Join-Path $tools 'uv\uv.exe'
if (-not (Test-Path $uv)) {
    'Downloading uv...'
    $url = 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip'
    $zip = Join-Path $downloads 'uv.zip'
    Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
    Invoke-WebRequest "$url.sha256" -OutFile "$zip.sha256" -UseBasicParsing
    $expected = ((Get-Content "$zip.sha256" -Raw) -split '\s+')[0]
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw 'uv download is damaged.' }
    Expand-Archive $zip (Join-Path $tools 'uv') -Force
}

# 2. Python packages, at the exact versions in uv.lock
$env:UV_CACHE_DIR = Join-Path $tools 'uv-cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'
Invoke-Checked $uv @('sync', '--locked', '--project', $root)

# 3. PostgreSQL
if (-not (Test-Path (Join-Path $pgBin 'postgres.exe'))) {
    $zip = Join-Path $downloads 'pg.zip'
    if (-not (Test-Path $zip)) {
        'Downloading PostgreSQL (about 370 MB)...'
        # Rename only when complete, so a broken download is never reused.
        Invoke-WebRequest "https://get.enterprisedb.com/postgresql/postgresql-$pgVersion-windows-x64-binaries.zip" `
            -OutFile "$zip.part" -UseBasicParsing
        Move-Item "$zip.part" $zip
    }
    # Skip the bundled pgAdmin, symbols and docs.
    # Full path: Git Bash puts its own tar first, and that one cannot read zip files.
    Invoke-Checked "$env:SystemRoot\System32\tar.exe" @('-xf', $zip, '-C', $tools, 'pgsql/bin', 'pgsql/lib', 'pgsql/share')
}

# 4. Passwords
if (-not (Test-Path $envFile)) {
    if (Test-Path $data) { throw '.pgdata exists but .env is missing. Restore .env, or delete .pgdata.' }
    $lines = @(
        'PROCUREMENT_DB_HOST=localhost', 'PROCUREMENT_DB_PORT=5433',
        'PROCUREMENT_DB_NAME=procurement', 'PROCUREMENT_DB_USER=procurement_etl',
        "PROCUREMENT_DB_PASSWORD=$(New-Password)",
        '# Read-only login for Power BI: user procurement_report',
        "PROCUREMENT_REPORT_PASSWORD=$(New-Password)"
    )
    [IO.File]::WriteAllLines($envFile, $lines)   # plain UTF-8, no byte order mark
}
$settings = @{}
Get-Content $envFile | Where-Object { $_ -match '^[A-Z_]+=' } | ForEach-Object {
    $key, $value = $_ -split '=', 2
    $settings[$key] = $value
}

# 5. Database server, reachable from this computer only
if (-not (Test-Path $data)) {
    $pwFile = Join-Path $downloads 'init.pw'
    [IO.File]::WriteAllText($pwFile, $settings.PROCUREMENT_DB_PASSWORD)
    try {
        Invoke-Checked (Join-Path $pgBin 'initdb.exe') @(
            '-D', $data, '-U', 'procurement_etl', '-E', 'UTF8', '--locale=C',
            '--auth=scram-sha-256', "--pwfile=$pwFile")
    }
    finally { Remove-Item $pwFile }
    Add-Content (Join-Path $data 'postgresql.conf') "port = 5433`nlisten_addresses = 'localhost'" -Encoding ascii
}
& (Join-Path $PSScriptRoot 'db.ps1') start

# 6. Database and read-only role
$env:PGPASSWORD = $settings.PROCUREMENT_DB_PASSWORD
$psql = Join-Path $pgBin 'psql.exe'
$login = @('-h', 'localhost', '-p', '5433', '-U', 'procurement_etl', '-v', 'ON_ERROR_STOP=1', '-q')
try {
    $exists = & $psql @login -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'procurement'"
    if ($exists -ne '1') { Invoke-Checked $psql ($login + @('-d', 'postgres', '-c', 'CREATE DATABASE procurement')) }
    $exists = & $psql @login -d postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname = 'procurement_report'"
    if ($exists -ne '1') {
        Invoke-Checked $psql ($login + @('-d', 'postgres', '-c',
            "CREATE ROLE procurement_report LOGIN PASSWORD '$($settings.PROCUREMENT_REPORT_PASSWORD)'"))
    }
}
finally { Remove-Item Env:PGPASSWORD }

''
'Setup finished. Next: .\.venv\Scripts\procurement run'
