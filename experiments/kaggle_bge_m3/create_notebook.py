"""Generate a small notebook using the same reviewed benchmark source."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def notebook():
    cells = [
        ("markdown", "# Private SUDO BTC BGE-M3 benchmark\nRun only after BTC upload permission is confirmed. CUDA required; no LLM. All inference/scoring lives in the attached allowlisted bundle, not duplicated notebook logic."),
        ("code", "import subprocess, sys\nsubprocess.run([sys.executable, '-m', 'pip', 'install', 'transformers==4.57.6', 'huggingface-hub==0.36.2', 'tokenizers==0.22.2', 'safetensors>=0.4.3,<1', 'sentencepiece>=0.2,<1'], check=True)"),
        ("code", "from pathlib import Path\nimport hashlib, json, shutil\nmanifests = list(Path('/kaggle/input').rglob('bundle_manifest.json'))\nassert len(manifests) == 1, 'Attach exactly one private SUDO input bundle'\nsource = manifests[0].parent\nmanifest = json.loads(manifests[0].read_text())\nfor name, record in manifest['files'].items():\n    path = (source / name).resolve()\n    assert path.is_relative_to(source.resolve())\n    assert hashlib.sha256(path.read_bytes()).hexdigest() == record['sha256'], name\nproject = Path('/kaggle/working/sudo_bge_project')\nassert not project.exists(), 'Restart session or choose a fresh project path'\nshutil.copytree(source, project)\nprint('Verified allowlisted bundle:', len(manifest['files']), 'files')"),
        ("code", "import torch\nassert torch.cuda.is_available(), 'Enable NVIDIA T4 GPU in notebook settings'\nprint(torch.cuda.get_device_name(0))\nsubprocess.run([sys.executable, str(project / 'experiments/kaggle_bge_m3/run_benchmark.py'), '--require-gpu', '--out', '/kaggle/working/bge_m3_outputs'], check=True)"),
        ("code", "from IPython.display import FileLink, Markdown, display\noutput = Path('/kaggle/working/bge_m3_outputs')\ndisplay(Markdown((output / 'README.md').read_text()))\ndisplay(FileLink(str(output / 'bge_m3_outputs.zip')))"),
    ]
    result = {"nbformat": 4, "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                     "language_info": {"name": "python"}}, "cells": []}
    for i, (kind, text) in enumerate(cells):
        cell = {"cell_type": kind, "id": f"bge-{i}", "metadata": {}, "source": text.splitlines(keepends=True)}
        if kind == "code":
            cell.update(execution_count=None, outputs=[])
        result["cells"].append(cell)
    return result


if __name__ == "__main__":
    (HERE / "bge_m3_benchmark.ipynb").write_text(json.dumps(notebook(), ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
