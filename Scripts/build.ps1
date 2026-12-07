param([string]$Python = 'python', [string]$CrtDirectory, [string]$Archive)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$release = Join-Path $root 'Release'
$target = Join-Path $release 'EasyPixelTool'
$staging = Join-Path $release '.packaging'
New-Item -ItemType Directory -Force -Path $release, $staging | Out-Null

if (-not $CrtDirectory) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (Test-Path -LiteralPath $vswhere) {
        $CrtDirectory = & $vswhere -products '*' -version '[17.0,18.0)' `
            -find 'VC\Redist\MSVC\*\x64\Microsoft.VC143.CRT\msvcp140.dll' |
            Sort-Object -Descending | Select-Object -First 1 | ForEach-Object { Split-Path -Parent $_ }
    }
}
if (-not $CrtDirectory) { throw 'Provide the Visual Studio 2022 x64 CRT REDIST directory via -CrtDirectory.' }
$env:EASYPIXEL_CRT_DIR = (Resolve-Path -LiteralPath $CrtDirectory).Path
$crt = Get-Item -LiteralPath (Join-Path $env:EASYPIXEL_CRT_DIR 'msvcp140.dll')
$env:EASYPIXEL_CRT_VERSION = $crt.VersionInfo.FileVersion
& $Python (Join-Path $PSScriptRoot 'package_notices.py') --check
if ($LASTEXITCODE -ne 0) { throw 'Package dependency versions do not match the third-party notices.' }

& $Python -m PyInstaller --noconfirm `
    --distpath (Join-Path $staging 'dist') --workpath (Join-Path $staging 'work') `
    (Join-Path $PSScriptRoot 'EasyPixelTool.spec')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller could not build EasyPixelTool.' }

$files = Join-Path $staging 'dist\EasyPixelTool'
Copy-Item -LiteralPath (Join-Path $root 'README.md') -Destination $files -Force
Copy-Item -LiteralPath (Join-Path $root 'Icon'), (Join-Path $root 'LICENSES') -Destination $files -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root 'LICENSE') -Destination (Join-Path $files 'LICENSES\EasyPixelTool-0BSD.txt')
$appData = Join-Path $files 'AppData'
New-Item -ItemType Directory -Force -Path $appData | Out-Null
[System.IO.File]::WriteAllText((Join-Path $appData 'data.json'), "{}`n")
$packageArgs = @($files)
if ($Archive) {
    $archivePath = [System.IO.Path]::GetFullPath($Archive)
    if ([System.IO.Path]::GetExtension($archivePath) -ne '.zip') { throw '-Archive must end in .zip.' }
    $packageArgs += @('--archive', $archivePath)
}
& $Python (Join-Path $PSScriptRoot 'package_notices.py') @packageArgs
if ($LASTEXITCODE -ne 0) { throw 'Could not complete the portable package.' }

New-Item -ItemType Directory -Force -Path $target | Out-Null
# Replace the runtime as a unit so an older local build cannot leave extra DLLs.
$installedRuntime = Join-Path $target '_internal'
$expectedRuntime = [System.IO.Path]::GetFullPath((Join-Path $release 'EasyPixelTool\_internal'))
if (Test-Path -LiteralPath $installedRuntime) {
    $oldRuntime = Get-Item -LiteralPath $installedRuntime -Force
    $targetItem = Get-Item -LiteralPath $target -Force
    $releaseItem = Get-Item -LiteralPath $release -Force
    if ($oldRuntime.FullName -ne $expectedRuntime -or
        (($oldRuntime.Attributes -bor $targetItem.Attributes -bor $releaseItem.Attributes) -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Existing runtime is outside the intended directory or goes through a junction.'
    }
    Remove-Item -LiteralPath $oldRuntime.FullName -Recurse -Force
}
Get-ChildItem -LiteralPath $files | Where-Object Name -ne 'AppData' | Copy-Item -Destination $target -Recurse -Force
$obsoleteDoc = Join-Path $target 'ARCHITECTURE.md'
if (Test-Path -LiteralPath $obsoleteDoc -PathType Leaf) {
    Remove-Item -LiteralPath $obsoleteDoc
}
$appData = Join-Path $target 'AppData'
New-Item -ItemType Directory -Force -Path $appData | Out-Null
$settings = Join-Path $appData 'data.json'
if (-not (Test-Path -LiteralPath $settings)) {
    [System.IO.File]::WriteAllText($settings, "{}`n")
}
Write-Output (Join-Path $target 'EasyPixelTool.exe')
Write-Output (Join-Path $target 'EasyPixelExport.exe')
