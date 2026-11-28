"""Generate and validate the M2 catalog offline from versioned product templates."""
from __future__ import annotations

import argparse
import csv
import io
import json
import operator
import random
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ecommerce_callcenter_agent.catalog.provider import (  # noqa: E402
    BTC_CATALOG, CATALOG_EXPORT, catalog_settings, encode_catalog, read_catalog_source, sha256,
)

TEMPLATES = ROOT / "configs/catalog_templates.json"
GENERATOR_VERSION = "1.0.0"
OPERATORS = {"<": operator.lt, "<=": operator.le}
PHONETIC = str.maketrans({"C": "K", "Q": "K", "F": "V", "Z": "S", "X": "S",
                          "I": "A", "E": "A", "O": "A", "U": "A", "Y": "A"})


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.upper().replace("Đ", "D"))
    return re.sub("[^A-Z0-9]", "", text)


def code_tokens(sku: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", sku.upper().removeprefix("SKU-"))


def edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, first in enumerate(a, 1):
        current = [i]
        for j, second in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[-1] + 1,
                               previous[j - 1] + (first != second)))
        previous = current
    return previous[-1]


def phonetic_code(tokens: list[str]) -> str:
    # Approximate confusable letters and unstressed vowels. Digits remain distinct.
    return re.sub(r"([A-Z])\1+", r"\1", "".join(tokens).translate(PHONETIC))


def compare(sku: str, other: str, limits: dict) -> dict:
    a, b = code_tokens(sku), code_tokens(other)
    left, right = set(a), set(b)
    edit = edit_distance("".join(a), "".join(b))
    token = len(left & right) / len(left | right)
    phonetic = edit_distance(phonetic_code(a), phonetic_code(b))
    reasons = []
    for failed, reason in (
        (sku == other, "exact_duplicate"),
        (normalized(sku) == normalized(other), "normalized_duplicate"),
        (edit < limits["min_edit_distance"], "edit_distance"),
        (token > limits["max_token_similarity"], "token_similarity"),
        (phonetic < limits["min_phonetic_distance"], "phonetic_distance"),
    ):
        if failed:
            reasons.append(reason)
    return {"sku": sku, "compared_to": other, "edit_distance": edit,
            "token_similarity": token, "phonetic_distance": phonetic,
            "rejection_reasons": "|".join(reasons)}


def sample(rng: random.Random, config: dict, group: dict, template: dict) -> dict:
    model = config["model_rule"].format(series=rng.choice(config["series"]),
                                        number=rng.randint(*config["model_number"]))
    brand = rng.choice(template["brand_pool"])
    attrs = {key: rng.choice(values) for key, values in template["attributes"].items()}
    attrs.update(model=model, warranty_months=rng.choice(group["warranty_months"]))
    low, high = template["price_vnd"]
    return {
        "sku": config["sku_rule"].format(type=template["sku_type"], model=model),
        "name": template["name_template"].format(brand=brand, model=model),
        "category": template["id"],
        "brand": brand,
        "list_price_vnd": rng.randint(low // 1000, high // 1000) * 1000,
        "attributes": attrs,
        "stock": rng.randint(*group["stock"]),
        "variants": [],
    }


def validate(product: dict, group: dict, template: dict) -> list[str]:
    attrs = product["attributes"]
    reasons = []
    if (not re.fullmatch(r"SKU-[A-Z0-9]+(?:-[A-Z0-9]+)+", product["sku"])
            or not all(product[key].strip() for key in ("name", "brand", "category"))
            or not template["price_vnd"][0] <= product["list_price_vnd"] <= template["price_vnd"][1]
            or not group["stock"][0] <= product["stock"] <= group["stock"][1]):
        reasons.append("schema_or_range")
    for rule in template["constraints"]:
        left, right = rule["left"], rule["right"]
        if not OPERATORS[rule["operator"]](attrs[left] * rule.get("left_multiplier", 1), attrs[right]):
            reasons.append(f"constraint:{left}{rule['operator']}{right}")
    return reasons


def generate(source_bytes: bytes, template_bytes: bytes, seed: int, count: int) -> dict:
    source, config = json.loads(source_bytes), json.loads(template_bytes)
    if type(count) is not int or count != 60:
        raise ValueError(f"M2 extended requires synthetic_count: 60, got {count}")
    if len(source["products"]) != 40:
        raise ValueError("M2 requires 40 BTC base products")
    groups = config["categories"]
    if {key: group["count"] for key, group in groups.items()} != dict.fromkeys(
            ("gia-dung", "thoi-trang", "me-be"), 20):
        raise ValueError("Expected a 20/20/20 taxonomy")
    rng = random.Random(seed)
    limits = config["validation"]
    if not (limits["max_attempts_per_type"] > 0
            and limits["min_edit_distance"] >= 1
            and limits["min_phonetic_distance"] >= 1
            and 0 <= limits["max_token_similarity"] <= 1):
        raise ValueError("Invalid SKU diversity thresholds or retry limit")
    seen_codes = [sku for product in source["products"]
                  for sku in [product["sku"], *(v["variant_sku"] for v in product["variants"])]]
    btc_variant_count = len(seen_codes) - 40
    seen_names = {normalized(p["name"]) for p in source["products"]}
    seen_types = set()
    products, records, rejected, comparisons = [], [], [], []
    for category, group in groups.items():
        for template in rng.sample(group["templates"], group["count"]):
            kind = template["product_type"]
            if template["id"] != f"{category}/{kind}" or kind in seen_types:
                raise ValueError(f"Invalid or duplicate product identity {template['id']}")
            for _ in range(limits["max_attempts_per_type"]):
                product = sample(rng, config, group, template)
                sku = product["sku"]
                reasons = validate(product, group, template)
                if normalized(product["name"]) in seen_names:
                    reasons.append("duplicate_product_identity")
                pairs = [compare(sku, other, limits) for other in seen_codes]
                conflicts = [pair for pair in pairs if pair["rejection_reasons"]]
                decision = {"product_type": kind, "template_id": template["id"],
                            "sampled_values": product, "sku_rule": config["sku_rule"],
                            "validation": "rejected" if reasons or conflicts else "accepted"}
                if reasons or conflicts:
                    rejected.append({**decision, "reasons": reasons, "sku_conflicts": conflicts})
                    continue
                comparisons.extend(pairs)
                records.append(decision)
                products.append(product)
                seen_codes.append(sku)
                seen_names.add(normalized(product["name"]))
                seen_types.add(kind)
                break
            else:
                raise ValueError(f"Could not generate 60 valid products: {template['id']} failed "
                                 f"after {limits['max_attempts_per_type']} attempts. "
                                 f"Last rejection: {rejected[-1]}")
    if len(products) != count:
        raise ValueError(f"Expected {count} valid products, generated {len(products)}")
    synthetic = {"source_btc_sha256": sha256(source_bytes), "products": products}
    merged = {**source, "products": source["products"] + products}
    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "template_version": config["version"],
        "template_sha256": sha256(template_bytes),
        "source_btc_sha256": sha256(source_bytes),
        "synthetic_catalog_sha256": sha256(encode_catalog(synthetic)),
        "generated_catalog_sha256": sha256(encode_catalog(merged)),
        "products": records,
        "rejected_candidates": rejected,
    }
    validation = {
        "result": "pass",
        "distribution": dict(Counter(p["category"].split("/")[0] for p in products)),
        "btc_base_count": 40,
        "btc_variant_count": btc_variant_count,
        "synthetic_count": len(products),
        "extended_base_count": len(merged["products"]),
        "exact_duplicates": 0,
        "normalized_duplicates": 0,
        "schema_errors": 0,
        "synthetic_identity_duplicates": 0,
        "accepted_comparisons": len(comparisons),
        "rejected_candidates": len(rejected),
        "thresholds": limits,
        "observed": {
            "min_edit_distance": min(p["edit_distance"] for p in comparisons),
            "max_token_similarity": max(p["token_similarity"] for p in comparisons),
            "min_phonetic_distance": min(p["phonetic_distance"] for p in comparisons),
        },
    }
    csv_output = io.StringIO()
    writer = csv.DictWriter(csv_output, fieldnames=list(comparisons[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(comparisons)
    return {
        "products.json": encode_catalog(merged),
        "generation_manifest.json": encode_catalog(manifest),
        "validation.json": encode_catalog(validation),
        "sku_similarity.csv": csv_output.getvalue().encode("utf-8"),
        "synthetic_products.json": encode_catalog(synthetic),
    }


def write_artifacts(output_dir: Path, artifacts: dict[str, bytes]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in artifacts.items():
        with NamedTemporaryFile(dir=output_dir, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
        try:
            temporary.replace(output_dir / name)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, help="Override catalog.generation.seed")
    parser.add_argument("--templates", type=Path, default=TEMPLATES)
    parser.add_argument("--output-dir", type=Path, default=CATALOG_EXPORT)
    args = parser.parse_args()
    settings = catalog_settings().get("generation", {})
    if not isinstance(settings, dict):
        parser.error("catalog.generation must be a mapping")
    seed = args.seed if args.seed is not None else settings.get("seed", 42)
    if type(seed) is not int:
        parser.error("catalog.generation.seed must be an integer")
    try:
        if args.output_dir.resolve().is_relative_to(BTC_CATALOG.parents[1]):
            raise ValueError("Catalog output must be outside dataset/btc")
        artifacts = generate(read_catalog_source(BTC_CATALOG), read_catalog_source(args.templates), seed,
                             settings.get("synthetic_count", 60))
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    write_artifacts(args.output_dir, artifacts)
    print(f"Generated 60 synthetic and 100 merged products in {args.output_dir}")


if __name__ == "__main__":
    main()
