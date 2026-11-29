$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$temporaryRoot = Join-Path $projectRoot "temp"
$runtimeRoot = Join-Path $temporaryRoot "runtime"
$downloadRoot = Join-Path $temporaryRoot "cache\vlc-runtime"
$target = Join-Path $runtimeRoot "vlc"
$version = "3.0.24"
$archiveName = "vlc-$version-win64.zip"
$archivePath = Join-Path $downloadRoot $archiveName
$runtimeExtractionDirectory = Join-Path $runtimeRoot "vlc-$version"
$expectedSha256 = "fcf30850371ad10c9373cc4f0f4501e7dee49e3e9ae9f20c72fb2661a1ca6323"
$downloadBase = "https://mirror.nju.edu.cn/videolan-ftp/vlc/$version/win64"

if (Test-Path -LiteralPath $target) {
    $existingVersion = (Get-Item -LiteralPath (Join-Path $target "libvlc.dll")).VersionInfo.FileVersion
    if ($existingVersion -eq $version -and (Test-Path -LiteralPath (Join-Path $target "plugins\codec\libavcodec_plugin.dll"))) {
        Write-Host "VLC $version runtime is already prepared." -ForegroundColor Green
    } else {
        throw "The existing VLC runtime directory is incomplete or has a different version: $target"
    }
} else {
    New-Item -ItemType Directory -Force -Path $runtimeRoot, $downloadRoot | Out-Null
    if (-not (Test-Path -LiteralPath $archivePath)) {
        Write-Host "Downloading the official VLC $version 64-bit runtime archive..."
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 600 "$downloadBase/$archiveName" -OutFile $archivePath
    }

    $actualSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $archivePath).Hash.ToLowerInvariant()
    if ($actualSha256 -ne $expectedSha256) {
        throw "VLC archive SHA-256 mismatch. Expected $expectedSha256, got $actualSha256."
    }

    Write-Host "Extracting the verified VLC runtime..."
    Expand-Archive -LiteralPath $archivePath -DestinationPath $runtimeRoot -Force
    if (-not (Test-Path -LiteralPath (Join-Path $runtimeExtractionDirectory "libvlc.dll"))) {
        throw "The VLC archive did not contain the expected runtime directory."
    }
    Move-Item -LiteralPath $runtimeExtractionDirectory -Destination $target
}

$cacheGenerator = Join-Path $target "vlc-cache-gen.exe"
$pluginDirectory = Join-Path $target "plugins"
if (-not (Test-Path -LiteralPath $cacheGenerator -PathType Leaf)) {
    throw "The VLC plugin cache generator is missing: $cacheGenerator"
}
Write-Host "Generating the VLC plugin cache..."
& $cacheGenerator $pluginDirectory
if ($LASTEXITCODE -ne 0) {
    throw "VLC plugin cache generation failed with exit code $LASTEXITCODE."
}
$pluginCache = Join-Path $pluginDirectory "plugins.dat"
if (-not (Test-Path -LiteralPath $pluginCache -PathType Leaf) -or (Get-Item -LiteralPath $pluginCache).Length -le 24) {
    throw "VLC plugin cache generation did not produce a populated cache: $pluginCache"
}
Write-Host "VLC $version runtime prepared at temp\runtime\vlc." -ForegroundColor Green
