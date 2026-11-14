"""The policy budget: cheap to cut bookkeeping, dangerous to cut conditions.

The Call Brief's budget may drop a profile fact and cost the agent a detail. This one may
not drop a policy clause, because "đổi trả trong 7 ngày" without "hàng phải còn nguyên
tem" is not a shorter policy -- it is a different and wrong one.

So the tests divide in two. The first half is about spending the budget on the right
thing: metadata before text, one document whole before four documents' opening lines. The
second half is about the case where even that is not enough, and the only safe answer is
to say the context is incomplete rather than hand over a severed clause.
"""
import json
import unittest

from ecommerce_callcenter_agent.agent.policy_budget import (
    POLICY_BUDGET_TOKENS, pack_policy, trim_item,
)


def chunk(chunk_id, *, source="chinh-sach-doi-tra.md", content="Nội dung chính sách.",
          title="Điều khoản", classification="public", **metadata):
    return {
        "chunk_id": chunk_id, "title": title,
        "document_title": "Chính sách đổi trả — Shop BTC (phiên bản 2026-10)",
        "content": content, "source": f"dataset/btc/policy/{source}",
        "version": "2026-10", "classification": classification, "score": 10.0,
        "metadata": {
            "effective_from": "2026-10-01", "effective_until": None,
            "date_basis": "order_created_at", "metadata_sources": ["CL-01"],
            "warnings": [], "btc_chunk_id": chunk_id,
            "source_sha256": "2ee0c869537e0860ffee7065790b2d7766004d12e2081670802a2d56",
            "source_heading": f"## [{chunk_id}] {title}", **metadata},
    }


def size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False))


class TrimmingTests(unittest.TestCase):
    def test_bookkeeping_goes_and_policy_text_stays(self):
        """A file hash, a heading that repeats the title and an id that repeats the id
        are about a third of every chunk and nothing a model can act on.
        """
        trimmed = trim_item(chunk("DT-01", content="Khách được đổi trong 7 ngày."))
        self.assertEqual(trimmed["content"], "Khách được đổi trong 7 ngày.")
        self.assertNotIn("source_sha256", trimmed.get("metadata", {}))
        self.assertNotIn("source_heading", trimmed.get("metadata", {}))
        self.assertNotIn("btc_chunk_id", trimmed.get("metadata", {}))
        self.assertNotIn("score", trimmed)

    def test_the_dates_that_decide_applicability_are_kept(self):
        trimmed = trim_item(chunk("DT-01", effective_until="2026-09-30"))
        self.assertEqual(trimmed["metadata"]["effective_from"], "2026-10-01")
        self.assertEqual(trimmed["metadata"]["effective_until"], "2026-09-30")

    def test_a_warning_survives_because_it_changes_what_the_agent_says(self):
        trimmed = trim_item(chunk("DT-01", warnings=["Không áp dụng cho hàng sale"]))
        self.assertEqual(trimmed["metadata"]["warnings"],
                         ["Không áp dụng cho hàng sale"])

    def test_classification_is_kept_so_the_access_check_still_has_evidence(self):
        """Dropping it would remove the proof that no restricted policy reached the
        prompt, not the risk that one did.
        """
        self.assertEqual(trim_item(chunk("DT-01"))["classification"], "public")

    def test_trimming_is_a_large_saving_on_its_own(self):
        original = chunk("DT-01")
        self.assertLess(size(trim_item(original)), size(original) * 0.75)


class GroupingTests(unittest.TestCase):
    def test_one_policy_is_packed_whole_before_a_second_is_started(self):
        """Four policies' opening sentences answer nothing. One policy with its
        qualifying clauses answers the question.
        """
        items = [chunk("DT-01", source="chinh-sach-doi-tra.md"),
                 chunk("BH-01", source="chinh-sach-bao-hanh.md"),
                 chunk("DT-02", source="chinh-sach-doi-tra.md"),
                 chunk("DT-03", source="chinh-sach-doi-tra.md")]
        packed, meta = pack_policy(items, budget=10_000)
        self.assertEqual([item["chunk_id"] for item in packed[:3]],
                         ["DT-01", "DT-02", "DT-03"],
                         "the first document's clauses arrive together")
        self.assertTrue(meta["complete"])

    def test_a_document_that_does_not_fit_is_left_out_whole(self):
        """Half a warranty policy beside a complete returns policy would read as though
        the warranty terms were only that much.
        """
        items = [chunk("DT-01"), chunk("DT-02"),
                 chunk("BH-01", source="chinh-sach-bao-hanh.md",
                       content="Bảo hành " * 200)]
        packed, meta = pack_policy(items, budget=250)
        kept = {item["chunk_id"] for item in packed}
        self.assertIn("DT-01", kept)
        self.assertNotIn("BH-01", kept)
        self.assertIn("BH-01", meta["omitted"])
        self.assertTrue(meta["complete"],
                        "dropping a lower-ranked document whole is not an incomplete "
                        "answer to the question that was asked")


class IncompleteContextTests(unittest.TestCase):
    def test_a_severed_top_policy_is_declared_rather_than_handed_over(self):
        """The case the whole module exists for. An agent told its policy context is
        partial can check; an agent handed a clause without its exceptions answers
        confidently and wrongly.
        """
        items = [chunk(f"DT-{index:02d}", content="Điều kiện áp dụng. " * 8)
                 for index in range(1, 6)]
        packed, meta = pack_policy(items, budget=260)
        self.assertFalse(meta["complete"])
        self.assertTrue(meta["omitted"])
        self.assertTrue(packed, "what fits is still offered, it is just labelled")
        self.assertLess(len(packed), len(items))

    def test_a_budget_too_small_for_even_one_clause_returns_nothing_and_says_so(self):
        items = [chunk("DT-01", content="Điều kiện " * 100)]
        packed, meta = pack_policy(items, budget=10)
        self.assertEqual(packed, [])
        self.assertFalse(meta["complete"])

    def test_nothing_retrieved_is_a_complete_answer_not_a_failed_one(self):
        """No policy matched is a fact about the question, not an error about the budget.
        Marking it incomplete would make the agent hedge about a policy that does not
        exist.
        """
        packed, meta = pack_policy([], budget=POLICY_BUDGET_TOKENS)
        self.assertEqual(packed, [])
        self.assertTrue(meta["complete"])
        self.assertEqual(meta["retrieved"], 0)


class ReportingTests(unittest.TestCase):
    def test_the_budget_reports_what_it_spent_and_what_it_started_from(self):
        items = [chunk(f"DT-{index:02d}") for index in range(1, 6)]
        _, meta = pack_policy(items, budget=POLICY_BUDGET_TOKENS)
        self.assertEqual(meta["budget"], POLICY_BUDGET_TOKENS)
        self.assertEqual(meta["retrieved"], 5)
        self.assertLessEqual(meta["tokens"], POLICY_BUDGET_TOKENS)
        self.assertGreaterEqual(meta["tokens_before"], meta["tokens"])

    def test_an_injected_counter_is_the_one_used(self):
        calls = []

        def counter(text: str) -> int:
            calls.append(text)
            return 10_000

        packed, meta = pack_policy([chunk("DT-01")], budget=600, count_tokens=counter)
        self.assertTrue(calls)
        self.assertEqual(packed, [])
        self.assertFalse(meta["complete"])


if __name__ == "__main__":
    unittest.main()
