"""Track the catalog used to produce a dataset and guard against mixed outputs."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from ecommerce_callcenter_agent.catalog.provider import ROOT, Catalog, encode_catalog

CATALOG_METADATA = "catalog_metadata.json"
BTC_OUTPUT = ROOT / "dataset/generated"
EXTENDED_OUTPUT = ROOT / "dataset/generated/extended"


def check_output_profile(output_dir: Path, catalog: Catalog, *, metadata_dir: Path | None = None) -> None:
    path = (metadata_dir or output_dir) / CATALOG_METADATA
    if catalog.mode == "extended":
        resolved = output_dir.resolve()
        if resolved.is_relative_to(ROOT / "dataset/btc"):
            raise ValueError("Use an extended output directory outside dataset/btc")
        if resolved.is_relative_to(BTC_OUTPUT) and not resolved.is_relative_to(EXTENDED_OUTPUT):
            raise ValueError(f"Use {EXTENDED_OUTPUT} or a separate extended output directory")
        if not path.exists() and output_dir.exists() and any(output_dir.iterdir()):
            raise ValueError(f"Existing output lacks catalog metadata at {path}; use a new directory")
    if path.exists() and json.loads(path.read_bytes()) != catalog.metadata():
        raise ValueError(f"Catalog mode or hash differs from {path}; use a new output directory")


def record_output_profile(output_dir: Path, catalog: Catalog, *, metadata_dir: Path | None = None) -> None:
    check_output_profile(output_dir, catalog, metadata_dir=metadata_dir)
    directory = metadata_dir or output_dir
    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(encode_catalog(catalog.metadata()))
    try:
        temporary.replace(directory / CATALOG_METADATA)
    finally:
        temporary.unlink(missing_ok=True)
