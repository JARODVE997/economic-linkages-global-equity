# ---------------------------------------------------------------------------
#  Run the repository gate. Works from any directory.
#
#      .\check.ps1              # the gate: every check, in order
#      .\check.ps1 -Update      # rewrite results\manifest_scripts.csv
#      .\check.ps1 -SelfTest    # prove each check can detect its own violation
#
#  Exists because a fresh PowerShell window opens in the user's home directory,
#  and `python src\check_repo.py` from there fails with a confusing
#  "No such file or directory" pointing at C:\Users\<name>\src. That cost five
#  round-trips in this project before anyone wrote three lines of PowerShell.
# ---------------------------------------------------------------------------

[CmdletBinding()]
param([switch]$Update, [switch]$SelfTest)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$argv = @()
if ($Update)   { $argv += "--update" }
if ($SelfTest) { $argv += "--self-test" }

python src\check_repo.py @argv
exit $LASTEXITCODE
