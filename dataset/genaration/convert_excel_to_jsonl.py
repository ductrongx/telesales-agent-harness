"""Convert each worksheet in dataset_seed.xlsx to one JSONL file.

Run from anywhere:
    python dataset/genaration/convert_excel_to_jsonl.py

The default input and output directory are both ``input_data`` beside this file.
Each Excel column becomes exactly one JSON key. Cells containing serialized
JSON arrays or objects are decoded, so json.loads() returns Python lists and
dicts for those values. Only the Python standard library is required.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from tempfile import TemporaryDirectory

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

# Excel stores these structured values as text. Decode them when exporting.
JSON_COLUMNS = {
    "CRM": {"orders", "sessions"},
    "Products": {"attributes", "variants"},
    "Promotions": {"applies_to", "conditions"},
    "Personal": {"patience_initial"},
    "customer_journey": {"coverage_tags"},
    "session": {
        "customer_constraints",
        "related_skus",
        "promotion_refs",
        "policy_refs",
        "customer_state_before",
        "facts_from_previous_sessions",
    },
}


def tag(name: str) -> str:
    return f"{{{MAIN_NS}}}{name}"


def column_index(reference: str) -> int:
    letters = re.match(r"[A-Z]+", reference)
    if letters is None:
        raise ValueError(f"Invalid cell reference: {reference!r}")
    index = 0
    for letter in letters.group():
        index = index * 26 + ord(letter) - ord("A") + 1
    return index - 1


def shared_strings(archive: ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    return [
        "".join(node.text or "" for node in item.iter(tag("t")))
        for item in root.findall(tag("si"))
    ]


def worksheets(archive: ZipFile) -> list[tuple[str, str]]:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {
        rel.attrib["Id"]: rel.attrib["Target"]
        for rel in relationships.findall(f"{{{PKG_REL_NS}}}Relationship")
    }
    result = []
    sheets = workbook.find(tag("sheets"))
    if sheets is None:
        return []
    for sheet in sheets:
        name = sheet.attrib["name"]
        target = targets[sheet.attrib[f"{{{REL_NS}}}id"]]
        path = (
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.normpath(posixpath.join("xl", target))
        )
        result.append((name, path))
    return result


def cell_value(cell: ET.Element, strings: list[str]):
    kind = cell.get("t", "n")
    value = cell.find(tag("v"))
    raw = value.text if value is not None else None
    if kind == "inlineStr":
        inline = cell.find(tag("is"))
        return "".join(node.text or "" for node in inline.iter(tag("t"))) if inline is not None else None
    if raw is None:
        return None
    if kind == "s":
        return strings[int(raw)]
    if kind == "b":
        return raw == "1"
    if kind in {"str", "e", "d"}:
        return raw
    try:
        return int(raw) if re.fullmatch(r"[+-]?\d+", raw) else float(raw)
    except ValueError:
        return raw


def sheet_rows(archive: ZipFile, path: str, strings: list[str]):
    root = ET.fromstring(archive.read(path))
    sheet_data = root.find(tag("sheetData"))
    if sheet_data is None:
        return
    for row in sheet_data.findall(tag("row")):
        values = {}
        for cell in row.findall(tag("c")):
            values[column_index(cell.attrib["r"])] = cell_value(cell, strings)
        if values:
            yield int(row.attrib["r"]), values


def convert_sheet(archive: ZipFile, name: str, path: str, strings: list[str], output_dir: Path) -> int:
    rows = iter(sheet_rows(archive, path, strings))
    try:
        _, header_cells = next(rows)
    except StopIteration:
        return 0

    headers = {index: value for index, value in header_cells.items() if isinstance(value, str) and value.strip()}
    if not headers or len(headers) != len(set(headers.values())):
        raise ValueError(f"Sheet {name!r} has missing or duplicate column headers")
    if any(index not in headers for index in header_cells):
        raise ValueError(f"Sheet {name!r} has unnamed column headers")

    filename = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") + ".jsonl"
    if filename == ".jsonl":
        raise ValueError(f"Sheet {name!r} cannot be mapped to a filename")
    output = output_dir / filename
    temporary = output.with_suffix(".jsonl.tmp")
    count = 0
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            for excel_row, cells in rows:
                if not any(value is not None and value != "" for value in cells.values()):
                    continue  # Excel may contain hundreds of formatted but empty rows.
                record = {header: cells.get(index) for index, header in headers.items()}
                if any(index not in headers and value not in (None, "") for index, value in cells.items()):
                    raise ValueError(f"Unnamed column data in {name}, row {excel_row}")
                for field in JSON_COLUMNS.get(name, set()):
                    raw = record.get(field)
                    if isinstance(raw, str) and raw.strip():
                        try:
                            record[field] = json.loads(raw)
                        except json.JSONDecodeError as error:
                            raise ValueError(f"Invalid JSON in {name}!{field}, row {excel_row}") from error
                stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                count += 1
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return count


def main() -> None:
    default_dir = Path(__file__).resolve().parent / "input_data"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=default_dir / "dataset_seed.xlsx")
    parser.add_argument("--output-dir", type=Path, default=default_dir)
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.input) as archive, TemporaryDirectory(dir=args.output_dir) as temporary:
        staging = Path(temporary)
        strings = shared_strings(archive)
        sheets = worksheets(archive)
        names = [re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") + ".jsonl" for name, _ in sheets]
        if len({name.casefold() for name in names}) != len(names) or ".jsonl" in names:
            raise ValueError("Worksheet names collide after filename normalization")
        for (name, path), filename in zip(sheets, names):
            count = convert_sheet(archive, name, path, strings, staging)
            if not (staging / filename).exists():
                raise ValueError(f"Empty worksheet {name}")
            print(f"{name}: {count} records")
        # Finish parsing all sheets before replacing the prepared JSONL.
        for filename in names:
            (staging / filename).replace(args.output_dir / filename)


if __name__ == "__main__":
    main()
