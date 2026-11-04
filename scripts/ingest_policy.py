"""Build a local policy index without optional model/vector dependencies."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from ecommerce_callcenter_agent.rag import ingest_policy


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=ROOT / "dataset/btc/policy")
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/index.json")
    args = parser.parse_args()
    print(json.dumps(ingest_policy(args.corpus, args.index), ensure_ascii=False, indent=2))
