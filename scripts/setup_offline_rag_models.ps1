param(
    [string]$JinaZip = ".\sudo-jina-v3-cpu.zip",
    [string]$BgeZip = ".\sudo-bge-m3-cpu.zip"
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$originalProjectEnvironment = $env:UV_PROJECT_ENVIRONMENT
$originalCacheDirectory = $env:UV_CACHE_DIR
Push-Location $repoRoot
try {
    $environment = Join-Path $repoRoot ".venv-rag-cpu"
    $python = Join-Path $environment "Scripts\python.exe"
    $sitePackages = Join-Path $environment "Lib\site-packages"
    $ready = (Test-Path -LiteralPath $python) -and
        (Test-Path -LiteralPath (Join-Path $sitePackages "ecommerce_callcenter_agent_repo.pth"))
    if ($ready) {
        & $python -c "import torch, transformers, sentence_transformers, fastapi, uvicorn; assert torch.version.cuda is None"
        $ready = ($LASTEXITCODE -eq 0)
    }
    if (-not $ready) {
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "Install uv first: https://docs.astral.sh/uv/" }
        if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $repoRoot ".uv-cache" }
        if (-not (Test-Path -LiteralPath $python)) {
            uv venv --python 3.12 $environment
            if ($LASTEXITCODE -ne 0) { throw "Could not create the isolated CPU environment" }
        }
        # Target the isolated RAG venv explicitly, even from an activated app shell.
        $env:UV_PROJECT_ENVIRONMENT = $environment
        uv sync --locked --extra rag-e5 --no-install-package torch --no-install-project
        if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
        uv pip install --python $python --index-url https://download.pytorch.org/whl/cpu "torch==2.6.0+cpu"
        if ($LASTEXITCODE -ne 0) { throw "CPU-only PyTorch installation failed" }
        New-Item -ItemType Directory -Path $sitePackages -Force | Out-Null
        Set-Content -LiteralPath (Join-Path $sitePackages "ecommerce_callcenter_agent_repo.pth") `
            -Value (Join-Path $repoRoot "src") -Encoding ASCII
    }

    $availableJinaZip = if ($JinaZip -and (Test-Path -LiteralPath $JinaZip -PathType Leaf)) { $JinaZip } else { "" }
    $availableBgeZip = if ($BgeZip -and (Test-Path -LiteralPath $BgeZip -PathType Leaf)) { $BgeZip } else { "" }
    $offlineModels = @()
    if ($availableJinaZip) { $offlineModels += "jina-v3" }
    if ($availableBgeZip) { $offlineModels += "bge-m3" }
    if ($offlineModels.Count -gt 0) {
        & (Join-Path $PSScriptRoot "install_offline_rag_models.ps1") `
            -JinaZip $availableJinaZip -BgeZip $availableBgeZip
        & $python (Join-Path $PSScriptRoot "verify_offline_rag_models.py") @offlineModels
        if ($LASTEXITCODE -ne 0) { throw "Offline ZIP smoke test failed" }
    }

    $missingModels = @()
    if (-not $availableJinaZip) { $missingModels += "jina-v3" }
    if (-not $availableBgeZip) { $missingModels += "bge-m3" }
    if ($missingModels.Count -gt 0) {
        $index = Join-Path $repoRoot "outputs\rag\index.json"
        if (-not (Test-Path -LiteralPath $index -PathType Leaf)) {
            & $python (Join-Path $PSScriptRoot "ingest_policy.py")
            if ($LASTEXITCODE -ne 0) { throw "Could not build the policy index" }
        }
        $oldHubOffline = $env:HF_HUB_OFFLINE
        $oldTransformersOffline = $env:TRANSFORMERS_OFFLINE
        try {
            $env:HF_HUB_OFFLINE = "0"
            $env:TRANSFORMERS_OFFLINE = "0"
            foreach ($model in $missingModels) {
                Write-Host "No ZIP for $model; loading its pinned revision from the local cache or Hugging Face."
                & $python (Join-Path $PSScriptRoot "dev\search_rag.py") `
                    "Dieu kien doi tra la gi?" --model $model --mode hybrid
                if ($LASTEXITCODE -ne 0) { throw "Could not load $model from Hugging Face. Check Internet access and retry." }
            }
        } finally {
            $env:HF_HUB_OFFLINE = $oldHubOffline
            $env:TRANSFORMERS_OFFLINE = $oldTransformersOffline
        }
    }
    Write-Host "Setup complete. Search with: .\.venv-rag-cpu\Scripts\python.exe scripts\dev\search_rag.py '...'"
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $originalProjectEnvironment
    $env:UV_CACHE_DIR = $originalCacheDirectory
    Pop-Location
}
