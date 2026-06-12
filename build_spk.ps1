# PowerShell script to compile Synology DSM 7 SPK package

$buildDir = "c:\Projects\Imou\spk_build"
$outputSpk = "c:\Projects\Imou\ImouAudioControl.spk"

Write-Host "=========================================" -ForegroundColor Green
Write-Host "   Compiling Imou Audio Manager SPK     " -ForegroundColor Green
Write-Host "=========================================" -ForegroundColor Green

# 1. Enforce Unix Line Endings (LF) and UTF-8 without BOM on all configuration files and scripts
Write-Host "[+] Ensuring Unix line endings and UTF-8 without BOM..." -ForegroundColor Cyan
$textFiles = @(
    "$buildDir\INFO",
    "$buildDir\conf\privilege",
    "$buildDir\conf\resource",
    "$buildDir\package\ui\config"
) + (Get-ChildItem -Path "$buildDir\scripts" -File).FullName

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

foreach ($file in $textFiles) {
    if (Test-Path $file) {
        Write-Host "    Processing [LF + NoBOM] on: $(Split-Path $file -Leaf)..." -ForegroundColor Gray
        $content = [System.IO.File]::ReadAllText($file)
        $unixContent = $content -replace "`r`n", "`n"
        [System.IO.File]::WriteAllText($file, $unixContent, $utf8NoBom)
    }
}

# 2. Compress the core application package into package.tgz
Write-Host "[+] Compressing package files into package.tgz..." -ForegroundColor Cyan
if (Test-Path "$buildDir\package.tgz") {
    Remove-Item "$buildDir\package.tgz" -Force
}

# Run native Windows tar.exe to compress package/ folder content
Push-Location "$buildDir"
try {
    # -c (create), -z (gzip), -f (file)
    & tar.exe -czf package.tgz -C package .
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create package.tgz"
    }
    Write-Host "    package.tgz created successfully." -ForegroundColor Green
}
finally {
    Pop-Location
}

# 3. Assemble the final SPK archive (.tar file)
Write-Host "[+] Assembling final imou_audio_control.spk..." -ForegroundColor Cyan
if (Test-Path $outputSpk) {
    Remove-Item $outputSpk -Force
}

Push-Location "$buildDir"
try {
    # We include metadata (INFO) first, then icons, configs (conf), and lifecycle scripts (scripts)
    # Enforces --format=ustar to comply with Synology's package metadata parser
    & tar.exe --format=ustar -cf "$outputSpk" INFO conf scripts package.tgz PACKAGE_ICON.PNG PACKAGE_ICON_256.PNG
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create final SPK"
    }
    Write-Host "=========================================" -ForegroundColor Green
    Write-Host " SUCCESS: imou_audio_control.spk created!" -ForegroundColor Green
    Write-Host " Output file: $outputSpk" -ForegroundColor White
    Write-Host "=========================================" -ForegroundColor Green
}
catch {
    Write-Error "Assembly failed: $_"
}
finally {
    # Clean up local package.tgz in source folder
    if (Test-Path "package.tgz") {
        Remove-Item "package.tgz" -Force
    }
    Pop-Location
}
