[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Server,
    [string]$RemoteProject = "/home/azureuser/.hosting/SolfaSite",
    [string]$DestinationDirectory = (Join-Path $HOME "SolfaSiteBackups")
)

$ErrorActionPreference = "Stop"

if ($RemoteProject -notmatch '^/[A-Za-z0-9._/-]+$') {
    throw "RemoteProject must be an absolute path containing only letters, numbers, '.', '_', '/', and '-'."
}
foreach ($tool in @("ssh", "scp")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "Required OpenSSH command '$tool' was not found."
    }
}

$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$remoteBackup = "$RemoteProject/backups"
$databaseName = "solfa-$stamp.dump"
$uploadsName = "uploads-$stamp.tgz"
$destination = [System.IO.Path]::GetFullPath($DestinationDirectory)
New-Item -ItemType Directory -Force -Path $destination | Out-Null

$remoteCommand = @"
set -eu
umask 077
cd '$RemoteProject'
mkdir -p backups
docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T postgres pg_dump -U solfa -Fc solfa > 'backups/$databaseName'
docker run --rm -v solfasite-prod_uploads:/u:ro ubuntu:24.04 tar czf - -C /u . > 'backups/$uploadsName'
"@ -replace "\r?\n", "; "

& ssh -o BatchMode=yes $Server $remoteCommand
if ($LASTEXITCODE -ne 0) {
    throw "Could not create the backup on the VM. Check SSH access and Docker permissions."
}

foreach ($name in @($databaseName, $uploadsName)) {
    $remoteFile = "${Server}:$remoteBackup/$name"
    & scp -o BatchMode=yes $remoteFile $destination
    if ($LASTEXITCODE -ne 0) {
        throw "Could not download $name. The remote copy was kept so you can retry."
    }
    $localFile = Join-Path $destination $name
    if (-not (Test-Path -LiteralPath $localFile -PathType Leaf) -or (Get-Item -LiteralPath $localFile).Length -eq 0) {
        throw "Downloaded backup is missing or empty: $localFile"
    }
}

$cleanup = "rm -f -- '$remoteBackup/$databaseName' '$remoteBackup/$uploadsName'"
& ssh -o BatchMode=yes $Server $cleanup
if ($LASTEXITCODE -ne 0) {
    Write-Warning "Local backups are ready, but temporary copies remain on the VM."
}

Write-Output "Backups saved to $destination"
Write-Output "Keep these files encrypted; they contain private account and score data."
