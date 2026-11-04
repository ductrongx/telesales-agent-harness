"""Download only benchmark ZIP/status/log through the GPU skill's CLI wrapper."""
import argparse
import importlib.util
from pathlib import Path
import zipfile


def main(args):
    spec = importlib.util.spec_from_file_location("kaggle_gpu_wrapper", args.skill)
    wrapper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wrapper)
    args.out.mkdir(parents=True, exist_ok=True)
    code, output = wrapper.kaggle("kernels", "output", args.ref, "-p", str(args.out),
        "--file-pattern", r"(bge_m3_outputs\.zip|status\.json|run\.log)$", "--force")
    print(output)
    if code:
        raise SystemExit(code)
    archives = list(args.out.rglob("bge_m3_outputs.zip"))
    if len(archives) != 1:
        raise RuntimeError("Completed benchmark ZIP not available; inspect downloaded logs/status")
    archive = archives[0]
    target = args.out / "verified_artifacts"
    target.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as stream:
        for member in stream.infolist():
            path = (target / member.filename).resolve()
            if not path.is_relative_to(target.resolve()):
                raise ValueError("Unsafe ZIP path")
        if stream.testzip() is not None:
            raise ValueError("Corrupt benchmark ZIP")
        stream.extractall(target)
    # The verifier expects the deliverable ZIP beside the unpacked files.
    import shutil
    shutil.copyfile(archive, target / archive.name)
    print(f"Artifacts extracted to {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, default=Path("C:/sudo/gpu-skills/skills/kaggle-gpu/scripts/kgpu.py"))
    parser.add_argument("--ref", default="phuongthao205/sudo-bge-m3-benchmark")
    parser.add_argument("--out", type=Path, required=True)
    main(parser.parse_args())
