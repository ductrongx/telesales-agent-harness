"""Consumer-visible role-context privacy boundaries for dataset generation."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

GEN_DIR = Path(__file__).resolve().parents[1] / "dataset" / "generation"
sys.path.insert(0, str(GEN_DIR))
import generate_dataset as generation


class GenerationRoleContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = generation.SeedData.load()

    def setUp(self):
        self.data = copy.deepcopy(self.__class__.data)
        self.session = copy.deepcopy(self.data.sessions["S001-2"])

    @staticmethod
    def serialized(value):
        return json.dumps(value, ensure_ascii=False)

    def test_customer_context_excludes_staff_only_crm_and_old_summaries(self):
        crm = self.data.customers[self.session["customer_id"]]
        crm["staff_only_injected"] = "CRM_STAFF_SECRET_91"
        crm["staff_summary"] = "CRM_OLD_SUMMARY_SECRET_92"
        crm["old_staff_summary"] = "CRM_OLD_SUMMARY_SECRET_92"
        payload = generation.customer_payload(self.data, self.session, [], [])
        encoded = self.serialized(payload)
        self.assertNotIn("CRM_STAFF_SECRET_91", encoded)
        self.assertNotIn("CRM_OLD_SUMMARY_SECRET_92", encoded)

    def test_sales_sees_private_plan_only_after_customer_speaks_it(self):
        session = self.session
        journey = self.data.journey_for(session)
        journey["hidden_blocker"] = "PLAN_MOTIVATION_SECRET_31"
        session["customer_constraints"] = {
            "budget": "PLAN_BUDGET_SECRET_32",
            "preferences": "PLAN_PREFERENCE_SECRET_33",
        }
        without_disclosure = generation.sales_payload(self.data, session, [], [])
        encoded = self.serialized(without_disclosure)
        for secret in ("PLAN_MOTIVATION_SECRET_31", "PLAN_BUDGET_SECRET_32", "PLAN_PREFERENCE_SECRET_33"):
            self.assertNotIn(secret, encoded)

        spoken = "I have a PLAN_MOTIVATION_SECRET_31 and PLAN_BUDGET_SECRET_32; PLAN_PREFERENCE_SECRET_33 matters."
        history = [{"session_id": "prior", "channel": "facebook", "call_date": "2026-01-01",
                    "turns": [{"idx": 1, "speaker": "C", "text": spoken}]}]
        disclosed = generation.sales_payload(self.data, session, history, [])
        for secret in ("PLAN_MOTIVATION_SECRET_31", "PLAN_BUDGET_SECRET_32", "PLAN_PREFERENCE_SECRET_33"):
            self.assertIn(secret, self.serialized(disclosed))

    def test_staff_playbook_is_sales_only_not_public_policy(self):
        session = self.session
        restricted = ("ghi-chu-nhap-hang-NOI-BO.md", "noi-quy-nhan-vien.md", "changelog.md")
        for index, name in enumerate(restricted):
            self.data.policies[name] += f"\nRESTRICTED_BODY_SECRET_{index}"
        sales = generation.sales_payload(self.data, session, [], [])
        customer = generation.customer_payload(self.data, session, [], [])
        sales_text = self.serialized(sales)
        customer_text = self.serialized(customer)
        self.assertIn("staff_instructions", sales)
        self.assertIn("playbook-telesale.md", sales_text)
        self.assertNotIn("playbook-telesale.md", {p["name"] for p in sales["source_facts"]["policies"]})
        self.assertNotIn("playbook-telesale.md", customer_text)
        self.assertNotIn("staff_instructions", customer)
        public_names = {p["name"] for p in sales["source_facts"]["policies"]}
        for index, name in enumerate(restricted):
            self.assertNotIn(name, public_names)
            self.assertNotIn(f"RESTRICTED_BODY_SECRET_{index}", sales_text)
            self.assertNotIn(f"RESTRICTED_BODY_SECRET_{index}", customer_text)

    def test_customer_region_precedence_and_fixed_agent_voice(self):
        crm = self.data.customers[self.session["customer_id"]]
        crm["region"] = "bac"
        for region in ("bac", "trung", "nam"):
            with self.subTest(region=region):
                session = {**self.session, "voice_region": region}
                customer = generation.customer_payload(self.data, session, [], [])
                sales = generation.sales_payload(self.data, session, [], [])
                self.assertEqual(customer["speaker_profile"], {"gender": "f", "region": region})
                self.assertEqual(customer["identity"]["region"], region)
                self.assertEqual(sales["speaker_profile"], {"gender": "f", "region": "nam"})
        session = {**self.session, "voice_region": None}
        self.assertEqual(generation.speaker_profile(self.data, session, "customer")["region"], "bac")

    def test_agent_context_has_no_customer_style_or_private_profile_metadata(self):
        crm = self.data.customers[self.session["customer_id"]]
        crm["writing_style"] = "STYLE_PROFILE_SECRET_71"
        crm["speaking_style"] = "SPEECH_PROFILE_SECRET_72"
        crm["private_profile_note"] = "PRIVATE_METADATA_SECRET_73"
        journey = self.data.journey_for(self.session)
        journey["hidden_blocker"] = "PRIVATE_PLAN_SECRET_74"
        agent_context = generation.sales_payload(self.data, self.session, [], [])
        encoded = self.serialized(agent_context)
        for secret in ("STYLE_PROFILE_SECRET_71", "SPEECH_PROFILE_SECRET_72",
                       "PRIVATE_METADATA_SECRET_73", "PRIVATE_PLAN_SECRET_74"):
            self.assertNotIn(secret, encoded)
        self.assertEqual(set(agent_context["speaker_profile"]), {"gender", "region"})
        self.assertEqual(agent_context["speaker_profile"], {"gender": "f", "region": "nam"})

    def test_transcript_metadata_never_crosses_roles_but_spoken_words_do(self):
        turns = [{"idx": 1, "speaker": "C", "text": "Chị muốn chuyển khoản.",
                  "private_plan": "UNSPOKEN_PLAN_SECRET", "staff_note": "UNSPOKEN_STAFF_SECRET"}]
        history = [{"session_id": "prior", "channel": "zalo", "call_date": "2026-01-01",
                    "staff_summary": "HISTORY_STAFF_SECRET", "turns": turns}]
        for payload_builder in (generation.customer_payload, generation.sales_payload):
            with self.subTest(role=payload_builder.__name__):
                payload = payload_builder(self.data, self.session, history, turns)
                encoded = self.serialized(payload)
                self.assertIn("Chị muốn chuyển khoản.", encoded)
                for secret in ("UNSPOKEN_PLAN_SECRET", "UNSPOKEN_STAFF_SECRET", "HISTORY_STAFF_SECRET"):
                    self.assertNotIn(secret, encoded)

    def test_customer_orders_keep_purchase_facts_without_internal_notes(self):
        session = self.data.sessions["S016-1"]
        order = self.data.orders["SRC-OD-C016-01"]
        order["staff_note"] = "ORDER_STAFF_SECRET"
        order["margin"] = "ORDER_MARGIN_SECRET"
        payload = generation.customer_payload(self.data, session, [], [])
        known = next(row for row in payload["known_orders"] if row["order_id"] == order["order_id"])
        self.assertEqual((known["sku"], known["created_date"], known["received_date"]),
                         ("SKU-SN-RUN1", "2026-10-11", "2026-10-13"))
        self.assertNotIn("ORDER_STAFF_SECRET", self.serialized(payload))
        self.assertNotIn("ORDER_MARGIN_SECRET", self.serialized(payload))

    def test_spoken_alternative_keeps_full_sku_warranty_in_sales_context(self):
        session = self.data.sessions["S069-1"]
        turns = [{"idx": 1, "speaker": "C", "text": "Mẫu Xiaomi Smart bốn Pro bảo hành bao lâu?"}]
        facts = generation.sales_payload(self.data, session, [], turns)["source_facts"]
        product = next(p for p in facts["products"] if p["sku"] == "SKU-XM-4P")
        self.assertEqual(product["attributes"]["warranty_months"], 24)
        self.assertEqual(product["attributes"]["room_area_m2"], 60)
        self.assertEqual(product["list_price_vnd"], 5490000)
        self.assertTrue(all(row["date"] <= session["call_date"] for row in facts["inventory_timeline"]))

    def test_spoken_order_references_preserve_repeated_and_leading_digits_without_staff_notes(self):
        session = self.data.sessions["S068-1"]
        order = self.data.customers["C032"]["orders"][0]
        order["tracking"] = "GHN007778"
        order["staff_note"] = "IDENTIFIER_STAFF_SECRET"
        for builder in (generation.customer_payload, generation.sales_payload):
            with self.subTest(role=builder.__name__):
                payload = builder(self.data, session, [], [])
                refs = {row["field"]: row for row in payload["spoken_identifiers"]}
                self.assertEqual(refs["order_id"]["value"], "OD301177")
                self.assertEqual(refs["order_id"]["spoken"], "O D ba không một một bảy bảy")
                self.assertEqual(refs["tracking"]["spoken"], "G H N không không bảy bảy bảy tám")
                self.assertNotIn("IDENTIFIER_STAFF_SECRET", self.serialized(payload["spoken_identifiers"]))
        chat = {**session, "channel": "zalo"}
        self.assertNotIn("spoken_identifiers", generation.customer_payload(self.data, chat, [], []))



if __name__ == "__main__":
    unittest.main()
