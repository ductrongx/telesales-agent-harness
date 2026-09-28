# SUDO Call-Center AI

Clean Python 3.11+ repository for building and evaluating a SUDO call-center AI agent.

This scaffold separates immutable BTC-provided ground truth from generated project artifacts.
Business logic is intentionally not implemented yet.

## Layout

- `data/btc/` - immutable BTC-provided ground truth, stored directly under this folder
- `data/generated/` - generated scenarios, conversations, audio, and metadata
- `src/` - application packages
- `scripts/` - command-line utility entry points
- `configs/` - configuration files
- `docs/` - project documentation
- `tests/` - test suite

BTC source data is expected to be available directly as:

- `data/btc/asr/`
- `data/btc/catalog/`
- `data/btc/eval/`
- `data/btc/policy/`
- `data/btc/rag/`
- `data/btc/schemas/`
- `data/btc/simulator/`
- `data/btc/test_set/`

## Getting Started

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` for local secrets and environment-specific settings.
