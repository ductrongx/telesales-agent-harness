param(
    [Parameter(Mandatory = $true)][ValidateSet("jina-v3", "bge-m3")][string]$Model,
    [Parameter(Mandatory = $true)][string]$Query,
    [string]$CallDate = "2026-10-15",
    [ValidateSet("dense", "hybrid")][string]$Mode = "hybrid"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $repoRoot ".venv-rag-cpu\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Run .\scripts\setup_offline_rag_models.ps1 first."
}
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
Push-Location $repoRoot
try {
    & $python (Join-Path $PSScriptRoot "search_rag.py") $Query `
        --call-date $CallDate --model $Model --mode $Mode
    if ($LASTEXITCODE -ne 0) { throw "Offline RAG search failed" }
} finally {
    Pop-Location
}
