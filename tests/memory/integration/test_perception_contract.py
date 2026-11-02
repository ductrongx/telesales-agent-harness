"""The contract between what perception names and what memory can store.

Memory never sees a customer's words, only the entities perception extracted, and
``candidates_from_entities`` drops every name the registry does not know. A key whose only
source is speech is therefore unreachable unless the perception prompt teaches the model to
emit that name -- and nothing on either side fails when it does not, because the memory tests
build their own entities with the right names already.

That is how ``has_children`` went missing from a real run: the customer said "nhà chị có bé
nhỏ", the prompt had never heard of the slot, and ``must_not_ask`` came back without it -- so
the agent was free to ask what the customer had answered.

These tests do not require the prompt to change; ``prompts/perception.py`` is the perception
module's. They make the gap a number that cannot drift: adding a slot name, or a registry key,
fails the first test and names the list to update.
"""
import re
import unittest

from ecommerce_callcenter_agent.memory.keys import _SPECS
from ecommerce_callcenter_agent.memory.models import SourceKind
from ecommerce_callcenter_agent.prompts.perception import PERCEPTION_PROMPT

#: Speech-only registry keys the perception prompt never names, so memory can never be
#: handed one. Each is a graded ``must_not_ask`` or ``must_carry_over`` slot. Closing the gap
#: means adding the names to that prompt; shrinking this list alone only hides it again.
UNREACHABLE_FROM_SPEECH = (
    "blocker",
    "competitor_price_vnd",
    "delivery_area",
    "has_children",
    "honorific",
    "objection",
    "payment",
    "price_quoted_vnd",
    "promo_code",
    "variant_sku",
)


def unnamed_speech_keys() -> list[str]:
    """Speech-only registry keys the prompt never names, as the code stands now."""
    return sorted(
        spec.btc_export_key for spec in _SPECS
        if SourceKind.CUSTOMER_UTTERANCE in spec.allowed_sources
        and not any(re.search(rf"\b{re.escape(name)}\b", PERCEPTION_PROMPT)
                    for name in spec.entity_map))


class PerceptionVocabularyTests(unittest.TestCase):
    def test_the_set_of_unreachable_keys_is_exactly_the_one_on_record(self):
        self.assertEqual(
            unnamed_speech_keys(), sorted(UNREACHABLE_FROM_SPEECH),
            "the gap between the perception prompt and the memory registry moved. If a slot "
            "name was added to the prompt, remove that key from UNREACHABLE_FROM_SPEECH and "
            "from the limitations section of docs/MEMORY.md. If a key was added to the "
            "registry, decide whether perception can name it before relying on it.")

    def test_the_five_keys_that_do_work_are_the_ones_the_prompt_names(self):
        """The other half of the number: if the prompt stopped naming ``budget_vnd`` the
        test above could be made to pass by editing the list. This one fails outright.
        """
        reachable = sorted(
            spec.btc_export_key for spec in _SPECS
            if SourceKind.CUSTOMER_UTTERANCE in spec.allowed_sources
            and any(re.search(rf"\b{re.escape(name)}\b", PERCEPTION_PROMPT)
                    for name in spec.entity_map))
        self.assertEqual(
            reachable,
            ["budget_vnd", "color", "product_advised", "room_area_m2", "size"])

    def test_a_tool_only_key_is_not_expected_in_the_prompt(self):
        """``order_id`` comes from a tool or CRM, never speech. Teaching perception to
        extract it would invite the model to report an order no tool confirmed.
        """
        order_id = next(spec for spec in _SPECS if spec.btc_export_key == "order_id")
        self.assertNotIn(SourceKind.CUSTOMER_UTTERANCE, order_id.allowed_sources)
        self.assertNotIn("order_id", UNREACHABLE_FROM_SPEECH)
        for name in order_id.entity_map:
            self.assertNotRegex(PERCEPTION_PROMPT, rf"\b{re.escape(name)}\b")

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
