<#
.SYNOPSIS
    Dump the parts of stl_gis the website needs into data\dumps\ (git-ignored), for the VPS.

.DESCRIPTION
    Makes a custom-format pg_dump (-Fc) of only the schemas the site reads:

        core      cleaned layers (buildings, roads, transit, flood, hydro, boundaries)
        net       the routable street network (pgRouting edges and vertices)
        analysis  hexes, flood exposure, transit access, the isochrones() function
        qc        network QC layers shown on the Transportation page
        basemap   display-only reference layers (parks, labels, hydro context)

    The raw schema (about 420 MB of source tables) is left out: nothing on the site reads it, and
    the read-only web roles can't see it anyway. Extensions (PostGIS, pgRouting) and the web roles
    are not in the dump; deploy/db/restore.sh creates them on the server.

    Next to the dump it writes stl_gis.txt with the date, the tool and extension versions, the
    file size and a SHA-256 hash (to check the copy on the VPS with sha256sum).

    The script never overwrites an existing dump unless you pass -Force.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\dump-db.ps1
    powershell -ExecutionPolicy Bypass -File scripts\dump-db.ps1 -Force
#>
param(
    [switch]$Force   # replace an existing data\dumps\stl_gis.dump
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Schemas = @('core', 'net', 'analysis', 'qc', 'basemap')
$OutDir = Join-Path $Repo 'data\dumps'
$Dump = Join-Path $OutDir 'stl_gis.dump'
$Manifest = Join-Path $OutDir 'stl_gis.txt'

function Say($msg) { Write-Host "[$(Get-Date -Format HH:mm:ss)] $msg" }

# --- settings from .env (libpq reads PGHOST, PGUSER, PGPASSWORD... from the environment) ----
$EnvFile = Join-Path $Repo '.env'
if (-not (Test-Path $EnvFile)) { throw "No .env file. Copy .env.example to .env first (docs/setup.md)." }
foreach ($line in Get-Content $EnvFile -Encoding UTF8) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') {
        Set-Item -Path "env:$($Matches[1])" -Value $Matches[2].Trim('"').Trim("'")
    }
}
$Db = if ($env:PGDATABASE) { $env:PGDATABASE } else { 'stl_gis' }
$PgBin = if ($env:PG_BIN) { $env:PG_BIN } else { 'C:\Program Files\PostgreSQL\18\bin' }
$PgDump = Join-Path $PgBin 'pg_dump.exe'
$Psql = Join-Path $PgBin 'psql.exe'
foreach ($tool in @($PgDump, $Psql)) {
    if (-not (Test-Path $tool)) { throw "$tool not found (set PG_BIN in .env)." }
}

if ((Test-Path $Dump) -and -not $Force) {
    throw "$Dump already exists. Rerun with -Force to replace it."
}
New-Item -ItemType Directory -Force $OutDir | Out-Null

# --- dump --------------------------------------------------------------------------------
# Write to a .part file first, so a failed or interrupted run never leaves a half-written dump
# under the real name.
$Part = "$Dump.part"
$SchemaArgs = $Schemas | ForEach-Object { "--schema=$_" }
Say "Dumping schemas $($Schemas -join ', ') of $Db to $Dump"
$t = Get-Date
& $PgDump --format=custom --dbname=$Db --file=$Part --no-password @SchemaArgs
if ($LASTEXITCODE -ne 0) {
    Remove-Item $Part -ErrorAction SilentlyContinue
    throw "pg_dump failed (exit code $LASTEXITCODE)."
}
Move-Item -Force $Part $Dump
$Seconds = [math]::Round(((Get-Date) - $t).TotalSeconds)

# --- manifest ----------------------------------------------------------------------------
$Size = (Get-Item $Dump).Length
$Hash = (Get-FileHash -Algorithm SHA256 $Dump).Hash.ToLower()
$Versions = & $Psql --dbname=$Db --no-password -XAt -c "SELECT current_setting('server_version') || ', ' || string_agg(extname || ' ' || extversion, ', ' ORDER BY extname) FROM pg_extension WHERE extname <> 'plpgsql'"
if ($LASTEXITCODE -ne 0) { throw 'psql failed while reading versions.' }
$Lines = @(
    "stl_gis dump for deployment (scripts/dump-db.ps1)"
    "created:   $(Get-Date -Format s)"
    "schemas:   $($Schemas -join ', ')"
    "server:    PostgreSQL $Versions"
    "pg_dump:   $(& $PgDump --version)"
    "file:      stl_gis.dump, $Size bytes ($([math]::Round($Size / 1MB)) MB), took $Seconds s"
    "sha256:    $Hash"
)
# UTF-8 without a byte-order mark and with Linux line endings, so Linux tools read them cleanly.
$Utf8 = New-Object System.Text.UTF8Encoding($false)
[IO.File]::WriteAllText($Manifest, ($Lines -join "`n") + "`n", $Utf8)
# In the format `sha256sum -c` expects: on the VPS, run it in data/dumps to check the copy.
[IO.File]::WriteAllText("$Dump.sha256", "$Hash  stl_gis.dump`n", $Utf8)

Say "Done in $Seconds s: $([math]::Round($Size / 1MB)) MB"
Say "Details in $Manifest"
