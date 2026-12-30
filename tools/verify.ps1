$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    if (!(Test-Path -LiteralPath 'out')) { New-Item -ItemType Directory -Path out | Out-Null }
    foreach ($file in Get-ChildItem -LiteralPath ui,companion,tools,tests,webagy -File | Where-Object { $_.Extension -in @(".js",".mjs",".cjs") }) {
        & node --check $file.FullName
        if ($LASTEXITCODE -ne 0) { throw "JavaScript check failed $($file.Name)" }
    }
    & python -X utf8 -B -m tools.check
    if ($LASTEXITCODE -ne 0) { throw 'Offline Python checks failed.' }
    & python -X utf8 -B -m tools.verify_project
    if ($LASTEXITCODE -ne 0) { throw 'Native project workflow validation failed.' }
    & python -X utf8 -B -m tools.verify_development
    if ($LASTEXITCODE -ne 0) { throw 'Direct development integration failed.' }
    & python -X utf8 -B -m tools.verify_environments
    if ($LASTEXITCODE -ne 0) { throw 'Project environment, npm build or background console check failed.' }
    & python -X utf8 -B -m tools.verify_twin
    if ($LASTEXITCODE -ne 0) { throw 'Concurrent twin task validation failed.' }
    & python -X utf8 -B -m tools.verify_natural
    if ($LASTEXITCODE -ne 0) { throw 'Automatic conversation and task isolation validation failed.' }
    $releaseOptions = @()
    if (Test-Path -LiteralPath 'runtime\wasi') {
        & python -X utf8 -B -m tools.verify_loop
        if ($LASTEXITCODE -ne 0) { throw 'WASI workflow validation failed.' }
        $releaseOptions += '--verified-wasi'
    } else {
        Write-Warning 'The bundled WASI runtime is absent. No project code or real isolated tests were run.'
    }
    $nodeOutput = & node --test --test-reporter=spec tests\companion.test.mjs tests\usage.test.mjs tests\pinned.test.mjs tests\quick-usage.test.mjs tests\chat-mirror.test.mjs tests\flow.test.mjs
    if ($LASTEXITCODE -ne 0) { $nodeOutput; throw 'Companion checks failed.' }
    $nodeOutput | Set-Content -LiteralPath 'out\companion-checks.txt' -Encoding utf8
    $nodeOutput
    & python -X utf8 -B -m tools.verify_quota_dom
    if ($LASTEXITCODE -ne 0) { throw 'Offline Chrome usage reader checks failed.' }
    & python -X utf8 -B -m tools.verify_restart
    if ($LASTEXITCODE -ne 0) { throw 'Cold-start workspace recovery failed.' }
    $result = & .\tools\smoke.ps1 | ConvertFrom-Json
    if (!$result.ok) { throw 'Desktop checks failed.' }
    $reference = & .\tools\smoke.ps1 -Reference | ConvertFrom-Json
    if (!$reference.ok) { throw 'Desktop 150% checks failed.' }
    [PSCustomObject]@{Desktop='150%'; Assertions=$reference.passed.Count; Screenshots=(Get-ChildItem -LiteralPath .\out -Filter 'agy-*.png').Count}
    [PSCustomObject]@{Desktop='passed'; Assertions=$result.passed.Count; Screenshots=(Get-ChildItem -LiteralPath .\out -Filter '??-*.png').Count}
    & python -X utf8 -B -m tools.release @releaseOptions
    if ($LASTEXITCODE -ne 0) { throw 'Release validation failed.' }
    # tools.release performs isolated installer validation before writing checksums.
} finally {
    Pop-Location
}
