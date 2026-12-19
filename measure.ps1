# Samples the desktop cat's CPU and memory use. Usage: .\measure.ps1 [seconds] [-Csv samples.csv]
param([int]$Seconds = 60, [string]$Csv = '')

$cim = Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'pythonw.exe','python.exe' -and $_.CommandLine -like '*cat.pyw*' } | Select-Object -First 1
if (-not $cim) { Write-Host 'The cat is not running.'; exit 1 }
$proc  = Get-Process -Id $cim.ProcessId
$cores = [Environment]::ProcessorCount
Write-Host "Sampling PID $($proc.Id) for $Seconds s ($cores logical cores)..."

$samples = @()
$prevCpu = $proc.TotalProcessorTime; $prevT = Get-Date
for ($i = 0; $i -lt $Seconds; $i++) {
    Start-Sleep -Seconds 1
    $proc.Refresh()
    $now = Get-Date
    $cpu = ($proc.TotalProcessorTime - $prevCpu).TotalSeconds / ($now - $prevT).TotalSeconds * 100
    $prevCpu = $proc.TotalProcessorTime; $prevT = $now
    $samples += [pscustomobject]@{ Second = $i + 1; CpuOneCore = $cpu; CpuPc = $cpu / $cores; WorkingMB = $proc.WorkingSet64 / 1MB; PrivateMB = $proc.PrivateMemorySize64 / 1MB }
}

$c = $samples | Measure-Object CpuOneCore -Average -Maximum
$w = $samples | Measure-Object WorkingMB -Average -Maximum
$m = $samples | Measure-Object PrivateMB -Average -Maximum
Write-Host ''
Write-Host ('CPU, share of whole PC : avg {0:N2}%   peak {1:N2}%' -f ($c.Average / $cores), ($c.Maximum / $cores))
Write-Host ('CPU, share of one core : avg {0:N1}%   peak {1:N1}%' -f $c.Average, $c.Maximum)
Write-Host ('RAM in use (working)   : avg {0:N0} MB  peak {1:N0} MB' -f $w.Average, $w.Maximum)
Write-Host ('RAM private (committed): avg {0:N0} MB  peak {1:N0} MB' -f $m.Average, $m.Maximum)
Write-Host ('Threads: {0}   Handles: {1}' -f $proc.Threads.Count, $proc.HandleCount)
if ($Csv) { $samples | Export-Csv -Path $Csv; Write-Host "Samples saved to $Csv" }
