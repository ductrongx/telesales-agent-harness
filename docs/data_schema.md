# Data Schema

## Source Data

BTC-provided ground truth belongs directly in `data/btc/` and should be treated as immutable.

Expected top-level source folders include `asr/`, `catalog/`, `eval/`, `policy/`, `rag/`,
`schemas/`, `simulator/`, and `test_set/`.

## Generated Data

Generated artifacts belong under `data/generated/`:

- `scenarios/`
- `conversations/`
- `audio/`
- `metadata/`

Schemas will be defined before dataset generation is implemented.
