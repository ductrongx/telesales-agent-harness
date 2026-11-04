"""Use the GPU skill wrapper, converting its emitted script into a private notebook.

Defaults to local emission only. Upload requires the explicit approval flag.
The small allowlisted bundle is embedded privately; no dataset license is assigned.
"""
import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def main(args):
    spec = importlib.util.spec_from_file_location("gpu_skill_wrapper", args.skill)
    wrapper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wrapper)
    bundle = args.bundle.resolve()
    manifest = json.loads((bundle / "bundle_manifest.json").read_text(encoding="utf-8"))
    expected = set(manifest["files"]) | {"bundle_manifest.json"}
    actual = {p.relative_to(bundle).as_posix() for p in bundle.rglob("*") if p.is_file()}
    if actual != expected:
        raise ValueError("Bundle contains unreviewed extra/missing files")
    for name, entry in manifest["files"].items():
        path = (bundle / name).resolve()
        if not path.is_relative_to(bundle) or hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Bundle changed since review")
    original_write = wrapper.write_kernel

    def notebook_kernel(directory, *positional, **kw):
        meta = original_write(directory, *positional, **kw)
        code = (directory / "run.py").read_text(encoding="utf-8")
        # A notebook cell must return normally on success: IPython treats even
        # SystemExit(0) as a cell error, unlike a script process.
        code = code.replace("\nsys.exit(code)\n", "\nif code:\n    raise RuntimeError(f'Benchmark process failed: {code}')\nprint('Notebook completed successfully')\n")
        notebook = {"nbformat": 4, "nbformat_minor": 5,
            "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}},
            "cells": [{"cell_type": "code", "id": "gpu-skill-runner", "metadata": {},
                       "execution_count": None, "outputs": [], "source": code.splitlines(keepends=True)}]}
        (directory / "bge_m3_benchmark.ipynb").write_text(json.dumps(notebook, indent=2), encoding="utf-8")
        meta.update(code_file="bge_m3_benchmark.ipynb", kernel_type="notebook", is_private=True)
        (directory / "kernel-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        (directory / "run.py").unlink()
        return meta

    wrapper.write_kernel = notebook_kernel
    if not args.approve_btc_upload:
        # Offline generation needs no account lookup or network request.
        wrapper.username = lambda: args.owner
    else:
        authenticated = wrapper.username()
        if authenticated != args.owner:
            raise ValueError("Authenticated Kaggle account differs from approved owner")

    @contextmanager
    def workspace_temp():
        parent = (ROOT / "outputs/kaggle-bge-m3/launch-temp").resolve()
        parent.mkdir(parents=True, exist_ok=True)
        path = parent / uuid4().hex
        path.mkdir()
        try:
            yield str(path)
        finally:
            if path.resolve().parent != parent:
                raise RuntimeError("Cleanup escaped launch temp directory")
            shutil.rmtree(path)

    # This managed Windows sandbox cannot read tempfile's mode-700 directories.
    wrapper.tempfile = SimpleNamespace(TemporaryDirectory=workspace_temp)
    options = SimpleNamespace(command=["python", "experiments/kaggle_bge_m3/run_benchmark.py", "--require-gpu"],
        project=str(bundle), name="sudo-bge-m3-benchmark", competition=None, gpu="t4", internet=True,
        wheels=None, resume_from=None, kernel_source=None, dataset=None, exclude=None,
        strict_gpu=True, install="pip", pip=None, req="experiments/kaggle_bge_m3/requirements.txt",
        docker_image=None, emit=None if args.approve_btc_upload else str(args.emit), dry_run=False,
        timeout=1800, no_wait=True, interval=30, out=None)
    wrapper.cmd_run(options)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, default=Path("C:/sudo/gpu-skills/skills/kaggle-gpu/scripts/kgpu.py"))
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--owner", default="phuongthao205")
    parser.add_argument("--emit", type=Path, default=ROOT / "outputs/kaggle-bge-m3/notebook")
    parser.add_argument("--approve-btc-upload", action="store_true",
                        help="Use only after the owner confirms BTC use on Kaggle and explicitly approves upload")
    main(parser.parse_args())
