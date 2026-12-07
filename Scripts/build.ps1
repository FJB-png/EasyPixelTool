param([string]$Python = 'python')

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$release = Join-Path $root 'Release'
$target = Join-Path $release 'EasyPixelTool'
$staging = Join-Path $release '.packaging'
New-Item -ItemType Directory -Force -Path $release, $staging | Out-Null

& $Python -m PyInstaller --noconfirm `
    --distpath (Join-Path $staging 'dist') --workpath (Join-Path $staging 'work') `
    (Join-Path $PSScriptRoot 'EasyPixelTool.spec')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller could not build EasyPixelTool.' }

$files = Join-Path $staging 'dist\EasyPixelTool'
New-Item -ItemType Directory -Force -Path $target | Out-Null
Copy-Item -Path (Join-Path $files '*') -Destination $target -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root 'README.md') -Destination $target -Force
$obsoleteDoc = Join-Path $target 'ARCHITECTURE.md'
if (Test-Path -LiteralPath $obsoleteDoc -PathType Leaf) {
    Remove-Item -LiteralPath $obsoleteDoc
}
Copy-Item -LiteralPath (Join-Path $root 'Icon') -Destination $target -Recurse -Force
$appData = Join-Path $target 'AppData'
New-Item -ItemType Directory -Force -Path $appData | Out-Null
$settings = Join-Path $appData 'data.json'
if (-not (Test-Path -LiteralPath $settings)) {
    [System.IO.File]::WriteAllText($settings, "{}`n")
}
Write-Output (Join-Path $target 'EasyPixelTool.exe')
Write-Output (Join-Path $target 'EasyPixelExport.exe')
