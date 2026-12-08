<#
 Comparteix i adjunta la impressora USB a Docker Desktop (WSL2) amb usbipd-win.
 Ús (PowerShell COM A ADMINISTRADOR la primera vegada, per fer el "bind"):
   .\scripts\attach-usb.ps1                 # autodetecta "POS"/"Printer" o usa -VidPid 0483:5743
   .\scripts\attach-usb.ps1 -VidPid 0483:5743
 Es queda en bucle i re-adjunta sola si es desconnecta (Ctrl+C per sortir).
 Tornar la impressora a Windows:  usbipd detach --hardware-id 0483:5743
#>
param([string]$VidPid = "0483:5743")

if (-not (Get-Command usbipd -ErrorAction SilentlyContinue)) { throw "Cal instal·lar usbipd-win (winget install usbipd)" }
$line = usbipd list | Select-String $VidPid | Select-Object -First 1
if (-not $line) { throw "No trobo el dispositiu $VidPid. Mira 'usbipd list'." }
if ($line -match "Not shared") {
    Write-Host "Compartint $VidPid (cal administrador)..."
    usbipd bind --hardware-id $VidPid
    if ($LASTEXITCODE -ne 0) { throw "bind ha fallat: executa aquest script com a administrador" }
}
Write-Host "Adjuntant $VidPid a WSL (auto-attach)..."
usbipd attach --wsl --hardware-id $VidPid --auto-attach
