# Adds the desktop cat to Windows startup (current user only) and starts it the same way Windows will.
# To undo: run .\uninstall_startup.ps1, or untick "Start with Windows" in the cat's menu.

param([string]$Python = '')     # optional: path to the pythonw.exe to use

# Find pythonw.exe: the one given, else the one next to python.exe on PATH (skipping the Store stub).
$pythonw = $Python
if (-not $pythonw) {
    $py = Get-Command python.exe -All -ErrorAction SilentlyContinue |
          Where-Object { $_.Source -notlike '*WindowsApps*' } | Select-Object -First 1
    if ($py) { $pythonw = Join-Path (Split-Path $py.Source) 'pythonw.exe' }
}
$script  = Join-Path $PSScriptRoot 'cat.pyw'
$startup = [Environment]::GetFolderPath('Startup')
$vbs     = Join-Path $startup 'Desktop Cat.vbs'

if (-not $pythonw -or -not (Test-Path $pythonw)) {
    Write-Error "pythonw.exe not found. Run: .\install_startup.ps1 -Python 'C:\path\to\pythonw.exe'"; exit 1
}

# A .vbs launcher starts pythonw hidden, so no console window flashes at login.
$line = 'CreateObject("WScript.Shell").Run """' + $pythonw + '"" ""' + $script + '""", 0, False'
Set-Content -Path $vbs -Value $line -Encoding ASCII
Write-Host "Startup entry written: $vbs"
Get-Content $vbs

# Restart the cat through the startup entry to prove it works.
Get-CimInstance Win32_Process | Where-Object { ($_.Name -in 'pythonw.exe','python.exe') -and $_.CommandLine -like '*cat.pyw*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep -Milliseconds 800
Start-Process wscript.exe -ArgumentList "`"$vbs`""
Start-Sleep -Seconds 4

$p = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'pythonw.exe' -and $_.CommandLine -like '*cat.pyw*' }
if ($p) { Write-Host "OK: cat is running from the startup entry (PID $($p.ProcessId))" -ForegroundColor Green }
else    { Write-Host "Cat did not start" -ForegroundColor Red; exit 1 }
