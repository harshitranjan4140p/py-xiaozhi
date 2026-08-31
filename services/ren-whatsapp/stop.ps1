$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$environmentFile = Join-Path $root ".runtime.env"
docker compose --project-directory $root --env-file $environmentFile down
