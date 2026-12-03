# PowerShell wrapper for the MoneyLine gateway client (Windows). Same commands as the bash form:
#   .\scripts\moneyline_gateway.ps1 status
#   .\scripts\moneyline_gateway.ps1 request --game KC [--dry-run] [--reason injury_update]
# Needs GATEWAY_REPO, GATEWAY_DISPATCH_TOKEN, MONEYLINE_DATA_KEY in your environment. Picks the repo venv Python if present,
# else py -3 / python. Passes all arguments through.
$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $PSScriptRoot "moneyline_gateway.py"
$venv = Join-Path $root ".venv\Scripts\python.exe"
if (Test-Path $venv) { & $venv $script @args }
elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3 $script @args }
else { & python $script @args }
exit $LASTEXITCODE
