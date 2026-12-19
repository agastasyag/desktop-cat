# Removes the desktop cat from Windows startup. Does not stop a cat that is already running.
$vbs = Join-Path ([Environment]::GetFolderPath('Startup')) 'Desktop Cat.vbs'
if (Test-Path $vbs) { Remove-Item $vbs; Write-Host "Removed $vbs" } else { Write-Host 'Not installed.' }
