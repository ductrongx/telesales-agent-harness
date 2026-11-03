"""Create an allowlisted Drive backup locally. Never upload or include credentials/weights."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def package(out):
    out.mkdir(parents=True, exist_ok=True)
    folders = [ROOT / "src/ecommerce_callcenter_agent/rag/evaluation",
               ROOT / "experiments/kaggle_bge_m3/results",
               ROOT / "experiments/kaggle_bge_m3/submitted"]
    files = {p.relative_to(ROOT).as_posix(): p for folder in folders if folder.exists() for p in folder.rglob("*")
             if p.is_file() and "__pycache__" not in p.parts}
    for backup in (ROOT / "outputs/rag-release/relocated", ROOT / "outputs/rag-restore"):
        if backup.exists():
            for folder in (backup / "experiments/kaggle_bge_m3/results",
                           backup / "experiments/kaggle_bge_m3/submitted",
                           backup / "src/ecommerce_callcenter_agent/rag/evaluation"):
                if folder.exists():
                    for path in folder.rglob("*"):
                        if path.is_file():
                            files.setdefault(path.relative_to(backup).as_posix(), path)
    if "experiments/kaggle_bge_m3/results/embeddings.npy" not in files:
        raise ValueError("Full BGE artifacts missing; restore the private Drive backup before repackaging")
    index = ROOT / "outputs/rag/retrieval-experiment/index.json"
    if not index.is_file():
        index = ROOT / "outputs/rag/index.json"
    if index.is_file():
        files[index.relative_to(ROOT).as_posix()] = index
    cache = ROOT / "outputs/rag/retrieval-experiment/e5-cache"
    files.update({p.relative_to(ROOT).as_posix(): p for p in cache.glob("*.npz")})
    manifest = {}
    target = out / "sudo-rag-artifacts.zip"
    if target.exists():
        raise ValueError("Archive already exists; choose a fresh --out to preserve prior backups")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(files.items()):
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError("Artifact escaped repository")
            if path.suffix in (".bin", ".safetensors", ".pt", ".pth") or path.name.startswith(".env"):
                raise ValueError("Forbidden artifact")
            manifest[name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size}
            archive.write(path, name)
        archive.writestr("drive_manifest.json", json.dumps(manifest, indent=2))
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise ValueError("Corrupt backup")
        for name, entry in manifest.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != entry["sha256"]:
                raise ValueError("Backup hash mismatch")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (out / "sudo-rag-artifacts.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    (out / "drive_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"archive": str(target), "files": len(manifest), "bytes": target.stat().st_size,
                      "sha256": digest, "uploaded": False}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/rag-release")
    package(parser.parse_args().out.resolve())
