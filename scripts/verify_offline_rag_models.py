from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "outputs" / "rag" / "index.json"
DATA = ROOT / "data" / "rag"


def main() -> None:
    if not INDEX.is_file():
        raise SystemExit(f"Policy index is missing: {INDEX}; run scripts/ingest_policy.py first")
    models = sys.argv[1:] or ["jina-v3", "bge-m3"]
    if any(model not in {"jina-v3", "bge-m3"} for model in models):
        raise SystemExit("Models must be jina-v3 or bge-m3")
    for model in models:
        env = os.environ.copy()
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        env["HF_MODULES_CACHE"] = str(DATA / "models-offline" / ".transformers_modules")
        env["SUDO_RAG_OFFLINE_MODELS"] = str(DATA / "models-offline")
        code = f'''import json, socket
from datetime import date
from ecommerce_callcenter_agent.rag.selected import _load_search
from ecommerce_callcenter_agent.rag.schemas import PolicyContext

def blocked(*args, **kwargs): raise RuntimeError("Network access attempted during offline verification")
socket.create_connection = blocked
socket.socket.connect = blocked
search = _load_search(r"{INDEX}", "{model}", "hybrid", r"{DATA}")
if not search._embedding_index.loaded_from_cache:
    raise RuntimeError("Passage cache was rebuilt instead of loaded")
result = search.search_policy("Điều kiện đổi trả là gì?", context=PolicyContext(call_date=date(2026, 11, 7)), top_k=5)
print(json.dumps({{"model":"{model}", "status":result.status, "offline":True,
  "network_blocked":True, "cache_loaded":search._embedding_index.loaded_from_cache,
  "cache_canonical_chunks":len(search._embedding_index.entries),
  "returned_chunk_ids":[hit.chunk.chunk_id for hit in result.items]}}, ensure_ascii=False, indent=2))
'''
        with tempfile.TemporaryDirectory(prefix="sudo-rag-empty-hf-") as hf_home:
            env["HF_HOME"] = hf_home
            subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True)


if __name__ == "__main__":
    main()
