param([switch]$Reference)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$test = Join-Path $root 'out\desktop-test'
$outputName = if ($Reference) { 'reference.json' } else { 'result.json' }
$options = if ($Reference) { '--smoke --reference' } else { '--smoke' }
$start = [datetime]::UtcNow
$process = Start-Process -FilePath (Join-Path $root 'WebAGY.exe') -WorkingDirectory $root -ArgumentList $options -WindowStyle Hidden -PassThru
if (!$process.WaitForExit(125000)) {
    $process.Kill()
    throw 'Desktop smoke watchdog expired'
}
if ($process.ExitCode -ne 0) {
    foreach ($name in $outputName,'error.txt','python.log') {
        $f = Join-Path $test $name
        if (Test-Path -LiteralPath $f) { Get-Content -LiteralPath $f -Tail 12 }
    }
    throw 'Desktop smoke failed'
}
$report = Get-Item -LiteralPath (Join-Path $test $outputName)
if ($report.LastWriteTimeUtc -lt $start) { throw 'No current desktop result' }
Get-Content -LiteralPath $report.FullName
