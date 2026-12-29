# Sends only THIS PC's internet traffic through the server, so it gets counted.
#   on:  .\one-pc.ps1 on -Gateway <address of the server>       off:  the same with off
# Temporary: a restart of the PC also undoes it. The normal connection settings are not changed.
param([Parameter(Mandatory)][ValidateSet('on', 'off')][string]$Mode, [Parameter(Mandatory)][string]$Gateway)
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
if (-not $admin) {
    Start-Process powershell.exe -Verb RunAs -Wait -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" $Mode -Gateway $Gateway"
} else {
    Start-Transcript "$env:TEMP\one-pc-via-server.log" -Force | Out-Null
    # Two half-internet routes win over the normal default route without replacing it.
    $halves = '0.0.0.0/1', '128.0.0.0/1'
    foreach ($p in $halves) {
        Get-NetRoute -DestinationPrefix $p -NextHop $Gateway -ErrorAction SilentlyContinue | Remove-NetRoute -Confirm:$false
    }
    if ($Mode -eq 'on') {
        # Forget which network card answered for the server earlier; Windows asks again.
        Remove-NetNeighbor -IPAddress $Gateway -Confirm:$false -ErrorAction SilentlyContinue
        $if = (Find-NetRoute -RemoteIPAddress $Gateway | Select-Object -First 1).InterfaceIndex
        foreach ($p in $halves) { New-NetRoute -DestinationPrefix $p -NextHop $Gateway -InterfaceIndex $if -PolicyStore ActiveStore | Out-Null }
        Start-Sleep 2
        # Undo at once if the internet does not work through the server.
        $ok = $false
        foreach ($i in 1..4) { if (Test-Connection 1.1.1.1 -Count 2 -Quiet) { $ok = $true; break } }
        "internet through the server works: $ok"
        if (-not $ok) { foreach ($p in $halves) { Remove-NetRoute -DestinationPrefix $p -NextHop $Gateway -Confirm:$false } }
    }
}
if (-not $admin) {
    if (Get-NetRoute -DestinationPrefix '0.0.0.0/1' -NextHop $Gateway -ErrorAction SilentlyContinue) { 'This PC now goes through the server.' }
    else { 'This PC uses the router directly (normal).' }
}
