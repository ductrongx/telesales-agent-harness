"""Resolve the catalog profile shared by runtime tools and offline pipelines."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "configs/model.yaml"
BTC_CATALOG = ROOT / "dataset/btc/catalog/products.json"
CATALOG_EXPORT = ROOT / "dataset/generated/catalog"
SYNTHETIC_CATALOG = CATALOG_EXPORT / "synthetic_products.json"
MODE_ENV = "ECCA_CATALOG_MODE"


def encode_catalog(document: dict) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


@lru_cache(maxsize=16)
def _read(path: Path, modified: int, size: int) -> bytes:
    return path.read_bytes()


def read_catalog_file(path: Path) -> bytes:
    stat = path.stat()
    return _read(path, stat.st_mtime_ns, stat.st_size)


def read_catalog_source(path: Path) -> bytes:
    # Git may check text files out with CRLF. Hash the same source on either OS.
    return read_catalog_file(path).replace(b"\r\n", b"\n")


@lru_cache(maxsize=4)
def _settings(payload: bytes) -> dict:
    section = (yaml.safe_load(payload) or {}).get("catalog", {})
    if not isinstance(section, dict):
        raise ValueError("catalog in configs/model.yaml must be a mapping")
    return section


def catalog_settings() -> dict:
    return _settings(read_catalog_file(CONFIG))


def catalog_mode() -> str:
    mode = os.environ.get(MODE_ENV, catalog_settings().get("mode", "btc"))
    if mode not in ("btc", "extended"):
        raise ValueError(f"Invalid catalog mode {mode!r}; expected btc or extended")
    return mode


@dataclass(frozen=True)
class Catalog:
    mode: str
    hash: str
    payload: bytes = field(compare=False, repr=False)

    def products(self) -> list[dict]:
        return json.loads(self.payload)["products"]

    def metadata(self) -> dict[str, str]:
        return {"catalog_mode": self.mode, "catalog_hash": self.hash}


@lru_cache(maxsize=4)
def _snapshot(mode: str, source: bytes, synthetic: bytes = b"") -> Catalog:
    payload = source
    if mode == "extended":
        document = json.loads(source)
        additions = json.loads(synthetic)
        if additions.get("source_btc_sha256") != sha256(source):
            raise ValueError("Extended catalog was built for a different BTC catalog. "
                             "Run python scripts/dataset/generate_catalog.py")
        if len(additions["products"]) != 60:
            raise ValueError("Extended catalog must contain 60 synthetic products. "
                             "Run python scripts/dataset/generate_catalog.py")
        payload = encode_catalog({**document, "products": document["products"] + additions["products"]})
    return Catalog(mode, sha256(payload), payload)


def active_catalog() -> Catalog:
    mode = catalog_mode()
    source = read_catalog_source(BTC_CATALOG)
    if mode == "btc":
        return _snapshot(mode, source)
    try:
        synthetic = read_catalog_file(SYNTHETIC_CATALOG)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Extended catalog missing at {SYNTHETIC_CATALOG}. "
                                "Run python scripts/dataset/generate_catalog.py") from exc
    return _snapshot(mode, source, synthetic)


def catalog_db_path(path: Path, catalog: Catalog) -> Path:
    """Use a separate persistent store for extended catalog-dependent state."""
    if catalog.mode == "btc" or str(path) == ":memory:":
        return path
    return path.with_name(f"{path.stem}.extended-{catalog.hash}{path.suffix}")
