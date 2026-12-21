"""Run the isolated local CPU VieNeu v3 Turbo dataset TTS pipeline."""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from dataset.generation.tts.vieneu_pipeline import main as run

    raise SystemExit(run())


if __name__ == "__main__":
    main()
