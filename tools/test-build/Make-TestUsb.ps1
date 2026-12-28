# Download the two latest successful fork test artifacts and assemble one NEMESIS USB ZIP.
param([string]$OutputDir = (Join-Path (Get-Location) 'ccnc-homeroute-test'))
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$OutputDir = [IO.Path]::GetFullPath($OutputDir)
$usbZip = Join-Path $OutputDir 'ccnc-homeroute-test-usb.zip'
if (Test-Path $OutputDir) { throw "Output directory already exists: $OutputDir. Choose a new -OutputDir." }
$work = Join-Path ([IO.Path]::GetTempPath()) ('nyx-test-usb-' + [guid]::NewGuid())
function Get-Build([string]$repo, [string]$destination) {
    $run = gh run list -R $repo --workflow nyx-test-package.yml --status success --limit 1 --json databaseId --jq '.[0].databaseId'
    if ($LASTEXITCODE -ne 0 -or -not $run) { throw "No successful test-package run in $repo" }
    New-Item -ItemType Directory $destination | Out-Null
    gh run download $run -R $repo -D $destination
    if ($LASTEXITCODE -ne 0) { throw "Artifact download failed for $repo run $run" }
    Write-Host "$repo build run $run"
}
function Find-One([string]$directory, [string]$pattern) {
    $found = @(Get-ChildItem $directory -File -Recurse | Where-Object { $_.Name -match $pattern })
    if ($found.Count -ne 1) { throw "Expected one artifact matching $pattern in $directory, found $($found.Count)." }
    return $found[0]
}
function Confirm-Digest($file, $checksum) {
    $entry = @(Get-Content -LiteralPath $checksum.FullName | Where-Object {
        $_ -match "^([0-9a-fA-F]{64})\s+\*?$([regex]::Escape($file.Name))$"
    })
    if ($entry.Count -ne 1) { throw "Missing unique checksum for $($file.Name)" }
    $expected = $entry[0].Substring(0,64)
    if ((Get-FileHash $file.FullName -Algorithm SHA256).Hash -ne $expected) {
        throw "Checksum mismatch: $($file.Name)"
    }
}
function Confirm-Descriptor($file, [string]$id, [bool]$expectWidget) {
    $zip = [IO.Compression.ZipFile]::OpenRead($file.FullName)
    try {
        $entry = $zip.GetEntry('NEMESIS.data')
        if (-not $entry) { throw "Package descriptor missing: $($file.Name)" }
        $reader = [IO.StreamReader]::new($entry.Open())
        try { $meta = $reader.ReadToEnd() } finally { $reader.Dispose() }
        if ($meta -notmatch "(?m)^id=$([regex]::Escape($id))\s*$") { throw "Wrong package ID: $($file.Name)" }
        if ($expectWidget -and (-not $zip.GetEntry('files/homeroute-widget.apk') -or
            $meta -notmatch '(?m)^package=dev\.nyx\.homeroute\s*$' -or
            $meta -notmatch 'ccnc\.gen5w@>=2\.1\.2\.1001')) {
            throw "HomeRoute artifact predates the embedded-APK USB build. Wait for the current workflow."
        }
    } finally { $zip.Dispose() }
}
try {
    New-Item -ItemType Directory $work | Out-Null
    Get-Build 'Nyx-Asteria/ccnc-gen5w' (Join-Path $work 'ccnc')
    Get-Build 'Nyx-Asteria/homeroute' (Join-Path $work 'homeroute')
    $cc = Find-One (Join-Path $work 'ccnc') '^ccnc\.gen5w-\d+(?:\.\d+)+-nemesis-package\.zip$'
    $hr = Find-One (Join-Path $work 'homeroute') '^homeroute-\d+(?:\.\d+)+\.zip$'
    $relink = Find-One (Join-Path $work 'homeroute') '^homeroute-\d+(?:\.\d+)+-ffmpeg-source-and-relink\.zip$'
    $ccHash = Find-One (Join-Path $work 'ccnc') '^ccnc\.gen5w-.*\.sha256$'
    $hrHash = Find-One (Join-Path $work 'homeroute') '^SHA256SUMS$'
    Confirm-Digest $cc $ccHash
    Confirm-Digest $hr $hrHash
    Confirm-Digest $relink $hrHash
    Confirm-Descriptor $cc 'ccnc.gen5w' $false
    Confirm-Descriptor $hr 'homeroute' $true
    $root = Join-Path $work 'USB'
    $packages = Join-Path $root 'packages'
    New-Item -ItemType Directory $packages -Force | Out-Null
    Copy-Item -LiteralPath $cc.FullName (Join-Path $packages 'ccnc.gen5w.zip')
    Copy-Item -LiteralPath $hr.FullName (Join-Path $packages 'homeroute.zip')
    $descriptor = @"
[nemesis]
version=1.1
type=list

[package.0]
path=packages/ccnc.gen5w.zip
name=ccNC for Gen5W (widget test)
short-desc=ccNC test build with live double-width widgets.

[package.1]
path=packages/homeroute.zip
name=HomeRoute (ccNC)
short-desc=CarPlay navigation widget and its companion APK.
"@
    [IO.File]::WriteAllText((Join-Path $root 'NEMESIS.data'), $descriptor.Replace("`r`n","`n")+"`n", [Text.Encoding]::ASCII)
    New-Item -ItemType Directory $OutputDir | Out-Null
    [IO.Compression.ZipFile]::CreateFromDirectory($root, $usbZip)
    Copy-Item -LiteralPath $relink.FullName $OutputDir
    Get-FileHash $usbZip -Algorithm SHA256
    Write-Host "USB archive: $usbZip"
    Write-Host 'Extract its contents onto the USB root. Install ccNC before HomeRoute.'
    Write-Host 'Keep the FFmpeg source/relink ZIP alongside the USB archive when distributing.'
} finally {
    if (Test-Path $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
