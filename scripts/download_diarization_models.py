"""Explicit setup-time download of local diarization model assets."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1] / "models" / "diarization"
SEGMENTATION_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
EMBEDDING_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/nemo_en_titanet_small.onnx"


def _download(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "ecommerce-callcenter-agent-model-setup"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as output:
            shutil.copyfileobj(response, output)
    except (OSError, urllib.error.URLError) as exc:
        destination.unlink(missing_ok=True)
        raise RuntimeError(f"Could not download {url}; check network access and retry setup") from exc


def download_sherpa(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    segmentation = destination / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"
    embedding = destination / "nemo_en_titanet_small.onnx"
    if not embedding.is_file():
        _download(EMBEDDING_URL, embedding)
    if segmentation.is_file():
        return
    with tempfile.TemporaryDirectory(prefix="diarization-") as temporary:
        temp = Path(temporary)
        archive = temp / "segmentation.tar.bz2"
        _download(SEGMENTATION_URL, archive)
        try:
            with tarfile.open(archive, "r:bz2") as tar:
                members = [member for member in tar.getmembers()
                           if member.name.startswith("sherpa-onnx-pyannote-segmentation-3-0/")
                           and (member.name.endswith("/model.onnx") or member.name.endswith("/README.md")
                                or member.name.endswith("/LICENSE"))]
                tar.extractall(temp, members=members, filter="data")
        except (tarfile.TarError, OSError) as exc:
            raise RuntimeError("Downloaded sherpa segmentation archive is invalid") from exc
        model = temp / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"
        if not model.is_file():
            raise RuntimeError("Sherpa segmentation archive did not contain model.onnx")
        shutil.copytree(model.parent, destination / model.parent.name, dirs_exist_ok=True)


def download_pyannote(destination: Path) -> None:
    import yaml

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if not token:
        raise RuntimeError("Pyannote setup requires HF_TOKEN with access accepted for pyannote/speaker-diarization-3.1 and its dependencies")
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        raise RuntimeError("Install setup dependency with: pip install 'huggingface_hub>=0.23'") from None
    snapshots = {
        "pyannote/speaker-diarization-3.1": destination / "speaker-diarization-3.1",
        "pyannote/segmentation-3.0": destination / "segmentation-3.0",
        # pyannote 3.x selects its embedding loader from this path's name.
        "pyannote/wespeaker-voxceleb-resnet34-LM":
            destination / "pyannote-wespeaker-voxceleb-resnet34-LM",
    }
    destination.mkdir(parents=True, exist_ok=True)
    try:
        for repo, local in snapshots.items():
            snapshot_download(repo_id=repo, token=token, local_dir=local)
    except Exception:
        raise RuntimeError(
            "Could not download all gated pyannote model dependencies. Accept each model's Hugging Face terms, "
            "verify HF_TOKEN access, then rerun this script; no server-side download fallback is used."
        ) from None
    config_file = snapshots["pyannote/speaker-diarization-3.1"] / "config.yaml"
    try:
        config = yaml.safe_load(config_file.read_text(encoding="utf-8"))
        parameters = config["pipeline"]["params"]
        for parameter, repo in (
            ("segmentation", "pyannote/segmentation-3.0"),
            ("embedding", "pyannote/wespeaker-voxceleb-resnet34-LM"),
        ):
            checkpoint = snapshots[repo] / "pytorch_model.bin"
            if not checkpoint.is_file():
                raise ValueError("Incomplete snapshot")
            parameters[parameter] = checkpoint.resolve().as_posix()
        config_file.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        raise RuntimeError("Pyannote snapshots are incomplete or have an unsupported configuration; rerun setup") from None



def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("sherpa-onnx", "pyannote"), default="sherpa-onnx")
    parser.add_argument("--model-dir", type=Path, help="Override models/diarization/<backend>")
    args = parser.parse_args()
    destination = args.model_dir or ROOT / args.backend
    try:
        if args.backend == "sherpa-onnx":
            download_sherpa(destination)
        else:
            download_pyannote(destination)
    except RuntimeError as exc:
        parser.exit(2, f"Error: {exc}\n")
    print(f"Diarization models downloaded to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
