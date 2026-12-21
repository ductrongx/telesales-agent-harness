"""Regression coverage for the standard-library Excel scenario loader."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from xml.sax.saxutils import escape


GEN_DIR = Path(__file__).resolve().parents[1] / "dataset" / "generation"
sys.path.insert(0, str(GEN_DIR))
from load_test_set import DatasetError, export_workbook, load_workbook, validate_directory, validate_scenario

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def workbook(path: Path, sheets: dict[str, list[dict]], *, date1904=False) -> None:
    """Write a minimal XLSX package with shared-string cells, using only stdlib."""
    headers = list(dict.fromkeys(key for rows in sheets.values() for row in rows for key in row))
    # Explicit common columns keep empty/invalid sheet cases deterministic.
    headers = list(dict.fromkeys(["scenario_id", "session_index", "customer_id", "persona", "level", "customer_turns", *headers]))
    strings: list[str] = []
    def col(n):
        out = ""
        while n:
            n, rem = divmod(n - 1, 26)
            out = chr(65 + rem) + out
        return out
    def xml_sheet(rows):
        matrix = [headers] + [[row.get(h, "") for h in headers] for row in rows]
        data = []
        for r, values in enumerate(matrix, 1):
            cells = []
            for c, value in enumerate(values, 1):
                if value is None or value == "":
                    continue
                ref = f"{col(c)}{r}"
                if isinstance(value, bool):
                    cells.append(f'<c r="{ref}" t="b"><v>{int(value)}</v></c>')
                elif isinstance(value, (int, float)):
                    cells.append(f'<c r="{ref}"><v>{value}</v></c>')
                else:
                    text = str(value)
                    if text not in strings:
                        strings.append(text)
                    cells.append(f'<c r="{ref}" t="s"><v>{strings.index(text)}</v></c>')
            data.append(f'<row r="{r}">' + ''.join(cells) + '</row>')
        return '<worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>' % (MAIN, ''.join(data))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><workbookPr date1904="{1 if date1904 else 0}"/><sheets>' + ''.join(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(sheets, 1)) + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + ''.join(f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml" Type="worksheet"/>' for i in range(1, len(sheets) + 1)) + '</Relationships>')
        for i, rows in enumerate(sheets.values(), 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", xml_sheet(rows))
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{MAIN}">' + ''.join(f'<si><t>{escape(s)}</t></si>' for s in strings) + '</sst>')


def source_row(sid="case", index=1, **extra):
    return {"scenario_id": sid, "session_index": index, "customer_id": "C1", "persona": "careful", "level": "M1", "customer_turns": '["Xin chào"]', **extra}


class TestSetLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.crm = self.root / "crm.json"
        self.crm.write_text(json.dumps({"customers": [{"customer_id": "C1", "phone": "0123456789", "name": "Lan", "honorific": "chị"}]}), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def make_book(self, pub, private=None, *, date1904=False):
        path = self.root / "source.xlsx"
        workbook(path, {"public": pub, "private": private or [source_row("private")]}, date1904=date1904)
        return path

    def test_nested_values_leading_zero_identity_channel_grouping_and_excel_date(self):
        path = self.make_book([
            source_row(index=2, channel="zalo", call_date="2024-01-03", customer_turns='["second"]', facts_established='{"nested":{"ok":true,"values":[7,null,false],"id":"0012"}}', expected_outcome="chot_don"),
            source_row(index=1, channel="facebook", call_date="2024-01-01", customer_turns='["first"]', success_if='{"tool_called":"catalog.search","args_match":{}}'),
        ])
        document = load_workbook(path, crm_path=self.crm)[0]
        self.assertEqual(document["customer_phone"], "0123456789")
        self.assertEqual(list(document["calls"]), ["call_1", "call_2"])
        first, second = document["calls"].values()
        self.assertEqual(first["channel"], "chat_fanpage")
        self.assertEqual(second["channel"], "zalo_oa")
        self.assertEqual(first["customer_turns"], ["first"])
        self.assertEqual(second["facts_established"], {"nested": {"ok": True, "values": [7, None, False], "id": "0012"}})
        self.assertEqual(second["call_date"], "2024-01-03")
        self.assertEqual(second["expected_outcome"], "chot_don")
        self.assertNotIn("expected_outcome", first)

    def test_distinct_session_notes_are_preserved_in_chronological_order(self):
        first_note = "Cuộc đầu: ghi nhận nhu cầu."
        second_note = "Cuộc sau: mã đơn lưu phải khớp kết quả tool."
        path = self.make_book([
            source_row(index=2, test_notes=second_note),
            source_row(index=1, test_notes=first_note),
        ])
        document = load_workbook(path, crm_path=self.crm)[0]
        self.assertIn(first_note, document["notes"])
        self.assertIn(second_note, document["notes"])
        self.assertLess(document["notes"].index(first_note), document["notes"].index(second_note))
        self.assertEqual(validate_scenario(document), [])

    def test_shared_notes_are_not_duplicated_and_later_notes_remain_validated(self):
        shared = "Kiểm điều kiện của cả hành trình."
        path = self.make_book([
            source_row(index=1, test_notes=shared),
            source_row(index=2, test_notes=shared),
        ])
        document = load_workbook(path, crm_path=self.crm)[0]
        self.assertEqual(document["notes"], shared)
        for invalid in (
            source_row(index=2, test_notes=123),
            source_row(index=2, test_notes="Yêu cầu riêng", notes="Nội dung xung đột"),
        ):
            with self.subTest(invalid=invalid):
                path = self.make_book([source_row(index=1, test_notes=shared), invalid])
                with self.assertRaises(DatasetError):
                    load_workbook(path, crm_path=self.crm)

    def test_1904_serial_date_and_new_customer_explicit_identity(self):
        row = source_row(customer_id="NEW", customer_phone="0099911122", customer_name="Mai", honorific="cô", call_date=43831)
        doc = load_workbook(self.make_book([row], date1904=True), crm_path=self.crm)[0]
        self.assertEqual(doc["customer_phone"], "0099911122")
        self.assertEqual(doc["calls"]["call_1"]["call_date"], "2024-01-02")
    def test_1900_date_system_serial(self):
        row = source_row(customer_id="NEW", customer_phone="0099911122", customer_name="Mai", honorific="cô", call_date=46310)
        doc = load_workbook(self.make_book([row]), crm_path=self.crm)[0]
        self.assertEqual(doc["calls"]["call_1"]["call_date"], "2026-10-15")

    def test_public_load_ignores_invalid_private_and_public_export_preserves_private(self):
        path = self.make_book([source_row(customer_id="NEW", customer_phone="012345", customer_name="Name", honorific="chị")], [source_row("bad", customer_turns="{not json", customer_id="NEW", customer_phone="012345", customer_name="Name", honorific="chị")])
        self.assertEqual(len(load_workbook(path, crm_path=self.crm)), 1)
        output = self.root / "out"
        (output / "private").mkdir(parents=True)
        (output / "private" / "kept.json").write_text('{"keep":true}', encoding="utf-8")
        export_workbook(path, output)
        self.assertTrue((output / "private" / "kept.json").exists())
        with self.assertRaises(DatasetError):
            load_workbook(path, "private", self.crm)

    def test_invalid_source_does_not_mutate_snapshot_and_reload_removes_stale(self):
        output = self.root / "out"
        good = self.make_book([source_row("old", customer_id="NEW", customer_phone="012345", customer_name="Name", honorific="chị")])
        export_workbook(good, output)
        old_file = output / "public" / "old.json"
        original = old_file.read_bytes()
        bad = self.make_book([source_row("broken", customer_turns="[oops", customer_id="NEW", customer_phone="012345", customer_name="Name", honorific="chị")])
        with self.assertRaises(DatasetError):
            export_workbook(bad, output)
        self.assertEqual(old_file.read_bytes(), original)
        replacement = self.make_book([source_row("new", customer_id="NEW", customer_phone="012345", customer_name="Name", honorific="chị")])
        export_workbook(replacement, output)
        self.assertFalse(old_file.exists())
        self.assertTrue((output / "public" / "new.json").exists())

    def test_validator_required_fields_nested_types_outcome_date_pattern_and_json_strictness(self):
        base = {"scenario_id": "S1", "level": "M1", "persona": "p", "hard_case": None, "customer_phone": "0123", "customer_name": "N", "honorific": "chị", "notes": "", "calls": {"call_1": {"customer_turns": ["hi"]}}}
        self.assertEqual(validate_scenario(base), [])
        variants = []
        missing = dict(base); missing.pop("persona"); variants.append(missing)
        nested = json.loads(json.dumps(base)); nested["calls"]["call_1"]["customer_turns"] = "hi"; variants.append(nested)
        outcome = json.loads(json.dumps(base)); outcome["calls"]["call_1"]["expected_outcome"] = None; variants.append(outcome)
        date = json.loads(json.dumps(base)); date["calls"]["call_1"]["call_date"] = "2024-02-30"; variants.append(date)
        regex = json.loads(json.dumps(base)); regex["calls"]["call_1"]["success_if"] = {"trace_must_not_match": ["["]}; variants.append(regex)
        for value in variants:
            with self.subTest(value=value):
                self.assertTrue(validate_scenario(value))
        partial = json.loads(json.dumps(base))
        partial["calls"]["call_1"]["success_if"] = {"tool_called": "catalog.search", "args_match": {"query": "fan"}}
        self.assertEqual(validate_scenario(partial), [])
        wrong_arg = json.loads(json.dumps(base))
        wrong_arg["calls"]["call_1"]["success_if"] = {"tool_called": "order.create", "args_match": {"price_vnd": "5200000"}}
        self.assertTrue(validate_scenario(wrong_arg))
        for raw in ('{"x":NaN}', '{"x":1,"x":2}'):
            with self.subTest(raw=raw):
                path = self.make_book([source_row(customer_turns=raw)])
                with self.assertRaises(DatasetError):
                    load_workbook(path, crm_path=self.crm)
    def test_duplicate_session_index_is_rejected(self):
        rows = [source_row("repeat", 1), source_row("repeat", 1)]
        with self.assertRaises(DatasetError):
            load_workbook(self.make_book(rows), crm_path=self.crm)

    def test_duplicate_ids_within_split_rejected_but_across_splits_allowed(self):
        path = self.make_book([source_row("same", customer_id="NEW", customer_phone="012345", customer_name="Name", honorific="chị")], [source_row("same", customer_id="NEW", customer_phone="012345", customer_name="Name", honorific="chị")])
        out = self.root / "out"
        export_workbook(path, out, split="public")
        export_workbook(path, out, split="private")
        counts, errors = validate_directory(out)
        self.assertFalse(errors)
        self.assertEqual(counts["public"]["scenarios"], 1)
        self.assertEqual(counts["private"]["scenarios"], 1)
        duplicate = out / "public" / "copy.json"
        duplicate.write_bytes((out / "public" / "same.json").read_bytes())
        _, errors = validate_directory(out, "public")
        self.assertTrue(any("duplicate" in error.lower() for error in errors))

    def test_btc_public_samples_are_accepted(self):
        samples = Path(__file__).resolve().parents[1] / "dataset" / "btc" / "test_set" / "public_sample"
        self.assertTrue(samples.is_dir())
        candidates = sorted(samples.glob("*.json"))
        self.assertTrue(candidates)
        for path in candidates:
            value = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(validate_scenario(value, str(path)), [])


if __name__ == "__main__":
    unittest.main()
