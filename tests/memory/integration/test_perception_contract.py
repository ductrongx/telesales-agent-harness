"""The contract between what perception names and what memory can store.

Memory never sees a customer's words, only the entities perception extracted, and
``candidates_from_entities`` drops every name the registry does not know. A key whose only
source is speech is therefore unreachable unless the perception prompt teaches the model to
emit that name -- and nothing on either side fails when it does not, because the memory tests
build their own entities with the right names already.

That is how ``has_children`` went missing from a real run: the customer said "nhà chị có bé
nhỏ", the prompt had never heard of the slot, and ``must_not_ask`` came back without it.

**Adding the names was tried, measured, and reverted.** Over the seven public scenarios,
three runs with seven extra slot names in the prompt scored a context carryover of 9.5%
(2/21) every time, against 19.0 / 14.3 / 19.0 (3-4/21) for the prompt as it stands. An
ablation isolated the cause: the extraction change kept in this branch scores the same as
before (19.0 / 14.3), so the loss came from the prompt alone. The traces say why --
``honorific`` was extracted eight times and is not in ``must_carry_over`` at all, while
``product_advised`` fell from eleven uses to eight and ``budget_vnd`` from four to one. More
instructions bought ungraded slots and diluted the graded ones.

So the gap stays open on purpose, and these tests keep it a number rather than a memory.
Closing it needs a better prompt than a longer one -- few-shot evidence for the slots that
are actually graded, measured the same way.

Three of the ten are a different problem and must never be in the prompt: a price we quoted,
the promo the pricing tool applied and the variant the catalog returned are *our* output.
Extracting them from the agent's own sentence would file them under ``customer_utterance``
and claim the customer said what we said. Extraction refuses them by name, and they have to
reach memory from the tool path instead -- which is eight of the twenty-one graded carryover
items, and the largest single piece of work left.
"""
import re
import unittest

from ecommerce_callcenter_agent.memory.keys import _SPECS
from ecommerce_callcenter_agent.memory.models import SourceKind
from ecommerce_callcenter_agent.prompts.perception import PERCEPTION_PROMPT

#: Speech-only registry keys the perception prompt never names, so memory can never be
#: handed one. Each is a graded ``must_not_ask`` or ``must_carry_over`` slot. Shrinking this
#: list without a measurement is how the reverted experiment would come back.
UNREACHABLE_FROM_SPEECH = (
    # The delivery address is read by the host from the customer's words (agent.memory), like
    # delivery_area; the perception prompt does not name it.
    "address",
    "competitor_price_vnd",
    "delivery_area",
    "has_children",
    "honorific",
    "payment",
    "price_quoted_vnd",
    # Not from an extracted entity by design: the customer's choice reaches it through the
    # reading of the reply (agent.advice), and a product merely named is product_interest.
    "product_advised",
    "promo_code",
    "variant_sku",
)

#: The subset of the above that is ours rather than the customer's. These stay out of the
#: prompt whatever happens to the rest, and extraction refuses them by name.
AGENT_SOURCED = ("price_quoted_vnd", "promo_code", "variant_sku")


def prompt_names(name: str) -> bool:
    """Does the prompt name this entity, as a whole word rather than inside another?"""
    return re.search(rf"\b{re.escape(name)}\b", PERCEPTION_PROMPT) is not None


def speech_keys(*, named: bool) -> list[str]:
    """Registry keys a customer may state, split by whether the prompt names one of them.

    One helper for both halves, so the two tests below cannot disagree about what "named"
    means -- an earlier version wrote the word-boundary pattern twice and one copy was
    silently wrong, which made the reachable set look empty.
    """
    return sorted(
        spec.btc_export_key for spec in _SPECS
        if SourceKind.CUSTOMER_UTTERANCE in spec.allowed_sources
        and any(prompt_names(entity) for entity in spec.entity_map) is named)


class PerceptionVocabularyTests(unittest.TestCase):
    def test_the_set_of_unreachable_keys_is_exactly_the_one_on_record(self):
        self.assertEqual(
            speech_keys(named=False), sorted(UNREACHABLE_FROM_SPEECH),
            "the gap between the perception prompt and the memory registry moved. If a slot "
            "name was added to the prompt, re-run scripts/dev/run_memory_eval.py and show the carryover "
            "did not fall before removing the key from this list: adding names has already "
            "been measured once and cost half the metric.")

    def test_the_keys_that_do_work_are_the_ones_the_prompt_names(self):
        """The other half of the number: if the prompt stopped naming ``budget_vnd`` the
        test above could be made to pass by editing the list. This one fails outright.
        """
        # ``blocker`` and ``objection`` joined on 2026-11-21, with their code tables (few-shot
        # evidence for two graded slots, not a longer list of names). Measured before this
        # list moved: BTC public sample CCR 47.6 -> 66.7, private 43.8-46.9 against an
        # earlier 37.5-56.2 range; the blockers then reached memory, which they never had.
        self.assertEqual(speech_keys(named=True),
                         ["blocker", "budget_vnd", "color", "objection", "product_interest",
                          "room_area_m2", "size"])

    def test_a_tool_only_key_is_not_expected_in_the_prompt(self):
        """``order_id`` comes from a tool or CRM, never speech. Teaching perception to
        extract it would invite the model to report an order no tool confirmed.
        """
        order_id = next(spec for spec in _SPECS if spec.btc_export_key == "order_id")
        self.assertNotIn(SourceKind.CUSTOMER_UTTERANCE, order_id.allowed_sources)
        self.assertNotIn("order_id", UNREACHABLE_FROM_SPEECH)
        for name in order_id.entity_map:
            self.assertFalse(prompt_names(name))

    def test_the_slots_we_produce_are_refused_by_extraction_not_merely_unprompted(self):
        """The prompt not naming them is a request a model can ignore. Extraction refusing
        them is the rule: an entity carrying our own output must not be filed as speech.
        """
        from ecommerce_callcenter_agent.perception.extract import AGENT_SOURCED as refused

        self.assertLessEqual(set(AGENT_SOURCED), set(refused))
        self.assertLessEqual(set(AGENT_SOURCED), set(UNREACHABLE_FROM_SPEECH))

    def test_the_agent_sourced_keys_are_a_measured_share_of_the_graded_carryover(self):
        """Eight of twenty-one required carryover items belong to these three keys, so the
        tool path is not a refinement -- it is the larger half of what is still missing.
        """
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[3]
        required, ours = 0, 0
        for path in sorted((root / "dataset" / "btc" / "test_set" / "public_sample")
                           .glob("*.json")):
            scenario = json.loads(path.read_text(encoding="utf-8"))
            for call in scenario["calls"].values():
                for key in call.get("must_carry_over") or []:
                    required += 1
                    ours += key in AGENT_SOURCED
        self.assertEqual((ours, required), (8, 21))

    def test_the_prompt_does_not_promise_slots_memory_silently_drops(self):
        """These are turn-local on purpose: ``sku``, ``qty``, ``category`` and the
        identifier refs serve this turn's tool calls and are not facts about the person.
        Listed so a future registry key under one of these names fails here.
        """
        from ecommerce_callcenter_agent.memory.extraction import TURN_LOCAL_ENTITIES
        from ecommerce_callcenter_agent.memory.keys import BY_EXPORT

        turn_local = {"sku", "category", "qty", "callback_at", "decision_maker",
                      "phone_ref", "zalo_id_ref", "fb_id_ref"}
        self.assertEqual(turn_local & set(BY_EXPORT), set())
        # Identifier refs must additionally be refused by name, not merely unregistered:
        # they carry vault tokens, and a durable fact built from one would store an
        # identifier under a profile key.
        self.assertLessEqual({"phone_ref", "zalo_id_ref", "fb_id_ref"},
                             set(TURN_LOCAL_ENTITIES))


if __name__ == "__main__":
    unittest.main()
