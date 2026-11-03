"""Repository entry point for dataset speech generation."""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from dataset.genaration.tts.pipeline import main as run

    run()


if __name__ == "__main__":
    main()
