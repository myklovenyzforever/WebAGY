$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    $csc = Join-Path ([Environment]::GetFolderPath('Windows')) 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    $sdk = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Microsoft Office\root\Office16\ADDINS\Microsoft Power Query for Excel Integrated\bin'
    if (Test-Path -LiteralPath 'runtime\webview\Microsoft.Web.WebView2.Core.dll') { $sdk = Join-Path $root 'runtime\webview' }
    $core = Join-Path $sdk 'Microsoft.Web.WebView2.Core.dll'
    if (!(Test-Path -LiteralPath $core)) { throw 'The local WebView2 SDK is missing.' }
    $icon = @()
    if (Test-Path -LiteralPath 'assets\WebAGY.ico') { $icon = @('/win32icon:assets\WebAGY.ico') }
    $common = @('/nologo','/platform:x64','/optimize+','/codepage:65001','/target:winexe','/r:System.Windows.Forms.dll','/r:System.Drawing.dll')
    & $csc @common @icon '/out:WebAGY.exe' '/r:System.Web.Extensions.dll' "/r:$core" 'desktop\Bootstrap.cs' 'desktop\Workbench.cs'
    if ($LASTEXITCODE -ne 0) { throw 'Desktop compilation failed.' }
    & $csc @common @icon '/out:WebAGY.Native.exe' '/define:NATIVE' 'desktop\Bootstrap.cs'
    if ($LASTEXITCODE -ne 0) { throw 'Native Messaging compilation failed.' }
    Write-Output 'WebAGY.exe + WebAGY.Native.exe built. No installation or registration.'
} finally {
    Pop-Location
}
