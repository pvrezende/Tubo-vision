param([Parameter(Mandatory=$true)][long]$Revision)
$ErrorActionPreference = 'Stop'
if ($Revision -lt 1) { throw 'Revisao invalida' }
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $stage = Join-Path $env:LOCALAPPDATA ("TuboVision-Recovery-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $stage | Out-Null
    docker compose run --rm --no-deps --volume "${stage}:/export" vision-backup python -m vision_backup export $Revision
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao recuperar. Nao use a pasta parcial.' }
    Write-Output "Arquivos verificados em $stage\recovery-$Revision"
} finally {
    Pop-Location
}
