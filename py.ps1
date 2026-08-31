# ---------------------------------------------------------------------------
#  Run any script in this repository, from anywhere.
#
#      .\py.ps1 src\fetch\fetch_concordance.py
#      .\py.ps1 src\linkage\build_pit_panel.py --lag-months 6
#      & "<full path>\py.ps1" src\check_repo.py
#
#  A fresh PowerShell window opens in the user's home directory, so
#  `python src\...` fails there with a confusing "No such file or directory"
#  pointing at C:\Users\<name>\src. That cost SIX round-trips in this project.
#  Task-specific runners (run_pit.ps1, check.ps1) each fixed one instance; this
#  fixes the class, which is what should have been written after the second.
#
#  Prints the script's SHA-256 so a pasted transcript identifies the code that
#  produced it - see DEF-045, where a run that predated a fix was
#  indistinguishable from a fix that had not worked.
# ---------------------------------------------------------------------------

[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(Mandatory = $true, Position = 0)][string]$Script,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Args
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

if (-not (Test-Path $Script)) {
    Write-Host "no such script in this repository: $Script" -ForegroundColor Red
    Write-Host "repo root is $PSScriptRoot"
    exit 1
}

$hash = (Get-FileHash -Algorithm SHA256 $Script).Hash.ToLower().Substring(0, 12)
Write-Host "$Script  sha256:$hash" -ForegroundColor DarkGray

python $Script @Args
exit $LASTEXITCODE
