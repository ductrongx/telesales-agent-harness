param(
    [string]$JinaZip = ".\sudo-jina-v3-cpu.zip",
    [string]$BgeZip = ".\sudo-bge-m3-cpu.zip",
    [string]$Checksums = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$checksumRows = @{}
if (-not [string]::IsNullOrWhiteSpace($Checksums)) {
    $checksumPath = (Resolve-Path $Checksums).Path
    foreach ($line in Get-Content -LiteralPath $checksumPath) {
        if ($line -match '^([A-Fa-f0-9]{64})\s+\*?(.+)$') {
            $checksumRows[[IO.Path]::GetFileName($Matches[2].Trim())] = $Matches[1].ToLowerInvariant()
        }
    }
}
Add-Type -AssemblyName System.Web.Extensions
$jsonSerializer = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$jsonSerializer.MaxJsonLength = [int]::MaxValue

function Get-CanonicalJson([object]$Value) {
    if ($null -eq $Value) { return "null" }
    if ($Value -is [System.Collections.IDictionary]) {
        $parts = foreach ($key in @($Value.Keys | Sort-Object -CaseSensitive)) {
            (ConvertTo-Json -InputObject ([string]$key) -Compress) + ":" + (Get-CanonicalJson $Value[$key])
        }
        return "{" + ($parts -join ",") + "}"
    }
    if ($Value -is [array] -or $Value -is [System.Collections.ArrayList]) {
        $parts = foreach ($item in $Value) { Get-CanonicalJson $item }
        return "[" + ($parts -join ",") + "]"
    }
    if ($Value -is [string]) { return ConvertTo-Json -InputObject $Value -Compress }
    if ($Value -is [bool]) { return $Value.ToString().ToLowerInvariant() }
    if ($Value -is [ValueType]) {
        return [Convert]::ToString($Value, [Globalization.CultureInfo]::InvariantCulture)
    }
    throw "Unsupported JSON value type: $($Value.GetType().FullName)"
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$packages = @()
if (-not [string]::IsNullOrWhiteSpace($JinaZip)) {
    $packages += @{ Path = (Resolve-Path $JinaZip).Path; Name = "jina-v3" }
}
if (-not [string]::IsNullOrWhiteSpace($BgeZip)) {
    $packages += @{ Path = (Resolve-Path $BgeZip).Path; Name = "bge-m3" }
}
if ($packages.Count -eq 0) { throw "Provide at least one model ZIP." }
$verified = @()

foreach ($package in $packages) {
    $zipName = [IO.Path]::GetFileName($package.Path)
    if (-not [string]::IsNullOrWhiteSpace($Checksums)) {
        if (-not $checksumRows.ContainsKey($zipName)) {
            throw "No SHA256 entry for $zipName in $checksumPath"
        }
        $actualZipHash = (Get-FileHash -LiteralPath $package.Path -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualZipHash -ne $checksumRows[$zipName]) {
            throw "SHA256 mismatch for $zipName. Do not install this archive."
        }
    }

    $stageRoot = Join-Path ([IO.Path]::GetTempPath()) ("sudo-rag-model-" + [guid]::NewGuid().ToString("N"))
    [IO.Directory]::CreateDirectory($stageRoot) | Out-Null
    try {
        $archive = [IO.Compression.ZipFile]::OpenRead($package.Path)
        try {
            foreach ($entry in $archive.Entries) {
                $target = [IO.Path]::GetFullPath((Join-Path $stageRoot $entry.FullName))
                $prefix = [IO.Path]::GetFullPath($stageRoot) + [IO.Path]::DirectorySeparatorChar
                if (-not $target.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and
                    $target -ne [IO.Path]::GetFullPath($stageRoot)) {
                    throw "Unsafe path in $zipName : $($entry.FullName)"
                }
            }
        } finally {
            $archive.Dispose()
        }
        [IO.Compression.ZipFile]::ExtractToDirectory($package.Path, $stageRoot)

        $manifestPath = Join-Path $stageRoot "manifest.json"
        if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "manifest.json missing in $zipName" }
        $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
        if ($manifest.model_name -ne $package.Name) { throw "Wrong model package in $zipName" }
        foreach ($file in $manifest.files) {
            $filePath = [IO.Path]::GetFullPath((Join-Path $stageRoot $file.path))
            $prefix = [IO.Path]::GetFullPath($stageRoot) + [IO.Path]::DirectorySeparatorChar
            if (-not $filePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
                throw "Unsafe file path in manifest: $($file.path)"
            }
            if (-not (Test-Path -LiteralPath $filePath -PathType Leaf)) { throw "Package file missing: $($file.path)" }
            $actual = (Get-FileHash -LiteralPath $filePath -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($actual -ne $file.sha256.ToLowerInvariant()) { throw "Package file hash mismatch: $($file.path)" }
            if ((Get-Item -LiteralPath $filePath).Length -ne [long]$file.size_bytes) { throw "Package file size mismatch: $($file.path)" }
        }
        $bundledIndex = Join-Path $stageRoot $manifest.index_file
        $bundledIndexHash = (Get-FileHash -LiteralPath $bundledIndex -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($bundledIndexHash -ne $manifest.index_sha256.ToLowerInvariant()) { throw "Index hash mismatch inside $zipName" }
        $verified += @{ Stage = $stageRoot; Manifest = $manifest; Name = $package.Name }
        $stageRoot = $null
    } finally {
        if ($stageRoot -and (Test-Path -LiteralPath $stageRoot)) {
            Remove-Item -LiteralPath $stageRoot -Recurse -Force
        }
    }
}

$indexHashes = @($verified | ForEach-Object { $_.Manifest.index_sha256 } | Select-Object -Unique)
if ($indexHashes.Count -ne 1) { throw "The model archives do not share the same policy index." }
$indexPath = Join-Path $repoRoot "outputs\rag\index.json"
if (Test-Path -LiteralPath $indexPath -PathType Leaf) {
    $localIndexHash = (Get-FileHash -LiteralPath $indexPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($localIndexHash -ne $indexHashes[0].ToLowerInvariant()) {
        $bundledIndex = Join-Path $verified[0].Stage $verified[0].Manifest.index_file
        $localObject = $jsonSerializer.DeserializeObject((Get-Content -LiteralPath $indexPath -Raw))
        $bundledObject = $jsonSerializer.DeserializeObject((Get-Content -LiteralPath $bundledIndex -Raw))
        $localCanonical = Get-CanonicalJson $localObject
        $bundledCanonical = Get-CanonicalJson $bundledObject
        if ($localCanonical -cne $bundledCanonical) {
            throw "Local policy index content differs from packaged cache. Rebuild matching passage embeddings before installing."
        }
        # The index is semantically identical; normalize its serialization to
        # the exact byte representation used for this cache's SHA256 key.
        Copy-Item -LiteralPath $bundledIndex -Destination $indexPath -Force
    }
} else {
    $indexSource = Join-Path $verified[0].Stage $verified[0].Manifest.index_file
    New-Item -ItemType Directory -Path (Split-Path $indexPath) -Force | Out-Null
    Copy-Item -LiteralPath $indexSource -Destination $indexPath
}

$offlineRoot = Join-Path $repoRoot "data\rag\models-offline"
$embeddingRoot = Join-Path $repoRoot "data\rag\embeddings"
New-Item -ItemType Directory -Path $offlineRoot,$embeddingRoot -Force | Out-Null
foreach ($item in $verified) {
    $target = Join-Path $offlineRoot $item.Name
    $stage = $item.Stage
    $backup = $null
    if (Test-Path -LiteralPath $target) {
        $backup = "$target.previous-$(Get-Date -Format 'yyyyMMddHHmmss')"
        Move-Item -LiteralPath $target -Destination $backup
    }
    try {
        Move-Item -LiteralPath $stage -Destination $target
        $item.Stage = $null
    } catch {
        if ($backup -and (Test-Path -LiteralPath $backup) -and -not (Test-Path -LiteralPath $target)) {
            Move-Item -LiteralPath $backup -Destination $target
        }
        throw
    }
    if ($backup -and (Test-Path -LiteralPath $backup)) {
        Remove-Item -LiteralPath $backup -Recurse -Force
    }
    $cachePath = Join-Path $target $item.Manifest.cache_file
    Copy-Item -LiteralPath $cachePath -Destination $embeddingRoot -Force
    Write-Host "Installed $($item.Manifest.model_id) revision $($item.Manifest.revision)"
    Write-Host "  passage cache: $($item.Manifest.cache_key) ($($item.Manifest.cache_variant_count) chunks)"
}
foreach ($item in $verified) {
    if ($item.Stage -and (Test-Path -LiteralPath $item.Stage)) {
        Remove-Item -LiteralPath $item.Stage -Recurse -Force
    }
}
Write-Host "Offline model setup complete under data\rag\models-offline."
