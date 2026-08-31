# ---------------------------------------------------------------------------
#  One-time WRDS credential setup.
#
#      .\setup_pgpass.ps1
#      .\setup_pgpass.ps1 -WrdsUser <username>
#
#  Writes %APPDATA%\postgresql\pgpass.conf, which is the file libpq itself reads
#  when psycopg2 connects. After this, every WRDS script in this repository runs
#  non-interactively and no password exists in any file under version control.
#
#  The prompt below does not echo and does not enter PowerShell history. The
#  password is held as a SecureString and converted only at the moment it is
#  written to the file.
#
#  To change or remove it, delete that file and run this again.
# ---------------------------------------------------------------------------

[CmdletBinding()]
param(
    [string]$WrdsUser
)

$ErrorActionPreference = "Stop"
$script:aclFailed = $false

$WrdsHost = "wrds-pgdata.wharton.upenn.edu"
$WrdsPort = "9737"
$WrdsDb   = "wrds"

# THE SAME RESOLUTION ORDER AS THE SCRIPTS THAT CONNECT: -WrdsUser, then
# $env:WRDS_USER, then wrds_user.txt, then a prompt. This file used to
# read wrds_user.txt or prompt, and ignore both of the other two - so an
# operator on the $WRDS_USER workflow was prompted here and could write a
# DIFFERENT username into pgpass.conf than the fetch scripts send. libpq
# matches pgpass lines on the username, so the result is a silent
# authentication failure with a correct password on disk.
#
# THE ORDER IS THE CONNECTING SCRIPTS' ORDER, and getting there took two
# wrong answers. libpq matches a pgpass line on the username the client
# sends, so the only order that cannot produce a silent authentication
# failure is the one `run_phase0.ps1` and the five WRDS modules use:
# $env:WRDS_USER before wrds_user.txt. The first fix here put the file first,
# to match `check_repo.resolve_username` - whose docstring says it uses "the
# same precedence the fetch scripts use" and whose body did not. So a repair
# written to stop two components disagreeing propagated the disagreement into
# a third, on the authority of a docstring nobody had checked against its own
# code. `resolve_username` is fixed too; all four agree now. Whitespace-only
# values are treated as absent, as `Resolve-WrdsUser` does. REV-012.
$userFile = Join-Path $PSScriptRoot "wrds_user.txt"
$fileUser = if (Test-Path $userFile) { (Get-Content $userFile -Raw).Trim() } else { "" }
if (-not [string]::IsNullOrWhiteSpace($WrdsUser)) {
    $user = $WrdsUser.Trim()
    $src  = "-WrdsUser"
} elseif (-not [string]::IsNullOrWhiteSpace($env:WRDS_USER)) {
    $user = $env:WRDS_USER.Trim()
    $src  = "`$env:WRDS_USER"
} elseif (-not [string]::IsNullOrWhiteSpace($fileUser)) {
    $user = $fileUser
    $src  = "wrds_user.txt"
} else {
    $user = (Read-Host "WRDS username").Trim()
    $src  = "prompt"
}
if ([string]::IsNullOrWhiteSpace($user)) {
    Write-Host "no WRDS username given - nothing to write." -ForegroundColor Red
    exit 1
}
Write-Host "username: $user  (from $src)"

# %APPDATA% OR NOTHING. `Join-Path` with a null first argument is a
# terminating error under $ErrorActionPreference = "Stop", so this line
# aborted with a stack trace off Windows - the exact hazard fixed in
# run_phase0.ps1 in the same round, in the file run_phase0.ps1 tells the
# operator to run. These runners are written for Windows PowerShell and this
# is a refusal rather than a port. REV-012.
if (-not $env:APPDATA) {
    Write-Host "This script writes %APPDATA%\postgresql\pgpass.conf, and there is no" -ForegroundColor Red
    Write-Host "%APPDATA% on this host. These runners are written for Windows PowerShell." -ForegroundColor Red
    Write-Host "On another platform, create the pgpass file libpq reads for you - usually" -ForegroundColor Red
    Write-Host "~/.pgpass, mode 600 - with one line:" -ForegroundColor Red
    Write-Host "  $WrdsHost`:$WrdsPort`:$WrdsDb`:<username>:<password>" -ForegroundColor Red
    exit 1
}
$pgdir  = Join-Path $env:APPDATA "postgresql"
$pgfile = Join-Path $pgdir "pgpass.conf"

if (Test-Path $pgfile) {
    $existing = Get-Content $pgfile | Where-Object { $_ -match [regex]::Escape($WrdsHost) }
    if ($existing) {
        Write-Host "pgpass.conf already has a WRDS entry." -ForegroundColor Yellow
        $go = Read-Host "replace it? [y/N]"
        if ($go -notmatch '^[Yy]') { Write-Host "left unchanged."; exit 0 }
    }
}

$secure = Read-Host "WRDS password" -AsSecureString
$bstr   = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)

    if ([string]::IsNullOrWhiteSpace($plain)) { throw "empty password - nothing written" }
    # A literal colon or backslash in a pgpass field must be escaped.
    # Use .NET Replace, NOT -replace: in -replace the REPLACEMENT string is
    # parsed for $-tokens and backslashes are taken literally, so '\\' ->
    # '\\\\' turns one backslash into four and the password silently fails.
    $escaped = $plain.Replace('\', '\\').Replace(':', '\:')

    New-Item -ItemType Directory -Path $pgdir -Force | Out-Null

    # @( ) IS LOAD-BEARING. A pipeline that yields exactly ONE object returns
    # a String, not an array, and `$lines += "..."` is then string
    # CONCATENATION rather than an append. On the commonest starting state -
    # a pgpass.conf holding one entry for some other database - this produced
    # a single fused line, and libpq reads everything after the fourth colon
    # as the password. So the WRDS username and password became part of the
    # credential sent to a THIRD-PARTY server, and the WRDS entry itself no
    # longer matched, so every WRDS script prompted anyway while this script
    # printed success. That is the precise leak this file exists to prevent,
    # and it appeared only when exactly one other entry was present - zero
    # entries and two entries both behaved. Verified against all four starting
    # states under a real PowerShell. DEF-093.
    $lines = @()
    if (Test-Path $pgfile) {
        $lines = @(Get-Content $pgfile | Where-Object { $_ -notmatch [regex]::Escape($WrdsHost) })
    }
    $lines += "${WrdsHost}:${WrdsPort}:${WrdsDb}:${user}:${escaped}"

    # Back up before rewriting a file that may hold other databases' credentials,
    # and never write it as ASCII - that silently mangles any non-ASCII character
    # in someone else's password to a question mark.
    if (Test-Path $pgfile) { Copy-Item $pgfile "$pgfile.bak" -Force }
    # NO BOM, ON EITHER POWERSHELL. `Set-Content -Encoding utf8` writes a BOM
    # under Windows PowerShell 5.1 - which is `powershell.exe` on every
    # Windows machine and is not excluded anywhere in this repository. On a
    # first run the WRDS line is the file's only line, so the BOM would prefix
    # the host field, libpq would never match the host, and the script would
    # print success while every WRDS call still prompted. WriteAllLines is
    # BOM-free on both. DEF-093.
    [IO.File]::WriteAllLines($pgfile, [string[]]$lines,
                             (New-Object Text.UTF8Encoding($false)))
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    Remove-Variable plain, escaped -ErrorAction SilentlyContinue
}

# Windows has no chmod; restrict the ACL to the current user instead.
# Restrict permissions inside try/catch: on an Azure-AD-joined machine the
# principal below may not resolve, and with ErrorActionPreference=Stop that
# would abort leaving the password on disk under inherited permissions.
# THE BACKUP HOLDS A PASSWORD TOO. The ACL block used to run on $pgfile
# alone, so `pgpass.conf.bak` kept %APPDATA%'s inherited permissions - SYSTEM
# and local Administrators - which is exactly what this block strips from the
# file beside it. It matters most at the one moment the README tells the
# author to run this script: after ROTATING the WRDS password, when the .bak
# is the only copy of the old one and nothing deletes it. Both files, same
# rules. DEF-093.
try {
foreach ($target in @($pgfile, "$pgfile.bak")) {
    if (-not (Test-Path $target)) { continue }
    $acl = Get-Acl $target
    $acl.SetAccessRuleProtection($true, $false)
    $acl.Access | ForEach-Object { $acl.RemoveAccessRule($_) | Out-Null }
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule(
        "$env:USERDOMAIN\$env:USERNAME", "FullControl", "Allow")))
    Set-Acl -Path $target -AclObject $acl
}
}
catch {
    $script:aclFailed = $true
    Write-Host ""
    Write-Host "WARNING: could not restrict permissions on $pgfile" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  The file contains your password. Restrict it yourself, or delete" -ForegroundColor Red
    Write-Host "  it and enter the password interactively instead." -ForegroundColor Red
}

Write-Host ""
Write-Host "wrote $pgfile" -ForegroundColor Green
if (Test-Path "$pgfile.bak") {
    Write-Host "a backup of the previous file is at $pgfile.bak - it holds the" -ForegroundColor Yellow
    Write-Host "PREVIOUS password. Delete it once you have confirmed the new one works." -ForegroundColor Yellow
}
# THIS LINE CONTRADICTED THE WARNING ABOVE IT. When the ACL block failed,
# the script printed "could not restrict permissions ... the file contains
# your password" and then, three lines later and unconditionally, "readable
# only by <user>". The one output an operator would act on said both things
# in the same block. REV-012.
if ($script:aclFailed) {
    Write-Host "NOT restricted - see the WARNING above. It is outside the repository," -ForegroundColor Red
    Write-Host "so it cannot be committed, but anyone on this machine can read it." -ForegroundColor Red
} else {
    Write-Host "readable only by $env:USERNAME. It is outside the repository, so it"
    Write-Host "cannot be committed."
}
Write-Host "Run .\run_phase0.ps1 now - it will not prompt."
