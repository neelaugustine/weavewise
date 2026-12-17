# Weavewise Host - allow inbound LAN connections to the Host app.
# Self-elevates (UAC prompt) if not already Administrator, then adds a
# program-scoped Windows Firewall rule for WeavewiseHost.exe. Profile "any"
# is deliberate: Windows marks many home/office Wi-Fi networks as Public,
# and a Private-only rule would silently block every client PC there.
param([string]$AppExe = '', [string]$ServerExe = '')

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $args = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($AppExe) { $args += " -AppExe `"$AppExe`"" }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $args -Wait
    exit
}

if (-not $AppExe) {
    $AppExe = Join-Path $PSScriptRoot 'WeavewiseHost.exe'
}
if (-not $ServerExe) {
    $ServerExe = Join-Path $PSScriptRoot 'server\WeavewiseServer.exe'
}
netsh advfirewall firewall delete rule name="Weavewise Host (LAN)" 2>$null | Out-Null
netsh advfirewall firewall add rule name="Weavewise Host (LAN)" dir=in action=allow program="$AppExe" enable=yes profile=any | Out-Null
if (Test-Path $ServerExe) {
    netsh advfirewall firewall delete rule name="Weavewise Host Server (LAN)" 2>$null | Out-Null
    netsh advfirewall firewall add rule name="Weavewise Host Server (LAN)" dir=in action=allow program="$ServerExe" enable=yes profile=any | Out-Null
}
