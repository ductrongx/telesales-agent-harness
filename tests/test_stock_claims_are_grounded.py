"""The agent may not deny a product or its stock without authoritative evidence.

In EXT-SUPERSEDE-01 the agent told a customer "shop không có sẵn ... màu trắng
size 38 trong catalog" and, a call later, "bên mình không có ... màu xám trong
kho". Stock was 5 and 9. In the same scenario it had itself reported both
correctly, after searching by product name and calling inventory.check on each
variant.

What changed was the query. ``catalog.search`` matches token-AND substrings over
name, brand, category and SKU only -- not variant colours, and with no accent
folding -- so "giày sneaker urban classic trắng 38" cannot match anything: the
catalog stores "trang", and 38 appears in no variant's parent SKU. The tool
returned ``items: []``, correctly and per its documented contract, and the agent
read that as proof of absence.

``grounded_output`` exists to stop exactly this, and missed it on vocabulary: its
pattern covered "còn hàng", "còn tồn" and "hết hàng", while both sentences above
said "không có". A guard that depends on the model's choice of synonym is not a
guard.

The second rule here is the one that makes the first worth having. A free-text
miss is not evidence of non-existence -- the tool's own description says matching
is narrow and accent-sensitive, so a miss means "these tokens did not match", not
"no such product". Authoritative evidence of absence is a search by exact sku, or
an inventory.check answering unknown_sku. Without that distinction the fix would
just teach the agent to say "không có trong catalog" instead, grounded on nothing.
"""
import unittest

from ecommerce_callcenter_agent.guardrails.output import grounded_output

#: Both refusals this guard can return begin by saying the agent has not verified
#: something. Asserting the shared stem keeps the test about the behaviour -- a claim
#: was withheld -- rather than about which of the two sentences came back.
REFUSAL = "chưa"


def state(*traces):
    return {"tool_calls": list(traces)}


def search(query=None, sku=None, items=()):
    args = {}
    if query is not None:
        args["query"] = query
    if sku is not None:
        args["sku"] = sku
    return {"name": "catalog.search", "args": args,
            "result": {"items": list(items), "total": len(items)}}


def inventory(sku, qty=None, error=None):
    result = {"sku": sku, "error": error} if error else {
        "sku": sku, "in_stock": bool(qty), "qty": qty}
    return {"name": "inventory.check", "args": {"sku": sku}, "result": result}


ITEM = {"sku": "SKU-SN-CAS", "name": "Giày sneaker Urban Classic"}


class NegativeStockClaimTests(unittest.TestCase):
    """The two sentences from the failed run, and the synonyms around them."""

    def test_the_white_denial_is_refused_when_only_a_free_text_search_ran(self):
        reply = ("Hiện tại shop không có sẵn đôi Giày sneaker Urban Classic "
                 "màu trắng size 38 trong catalog.")

        grounded = grounded_output(
            reply, state(search(query="giày sneaker urban classic trắng 38")))

        self.assertNotEqual(grounded, reply)
        self.assertIn(REFUSAL, grounded)

    def test_the_grey_denial_is_refused_when_only_a_free_text_search_ran(self):
        reply = ("Hiện tại bên mình không có giày sneaker Urban Classic "
                 "màu xám trong kho.")

        grounded = grounded_output(
            reply, state(search(query="giày sneaker urban classic xám")))

        self.assertNotEqual(grounded, reply)
        self.assertIn(REFUSAL, grounded)

    def test_every_way_of_saying_it_is_covered(self):
        """A guard that depends on the model's synonym is not a guard."""
        for sentence in (
            "Sản phẩm này hiện không có sẵn ạ.",
            "Mẫu này bên mình không còn hàng.",
            "Dạ hết hàng rồi anh.",
            "Hiện chưa có màu này trong kho.",
            "Shop không có mẫu đó trong danh mục sản phẩm.",
            "Size 38 màu trắng đang hết ạ.",
        ):
            with self.subTest(sentence=sentence):
                grounded = grounded_output(sentence, state())
                self.assertNotEqual(grounded, sentence)
                self.assertIn(REFUSAL, grounded)


class AuthoritativeEvidenceTests(unittest.TestCase):
    def test_an_inventory_check_grounds_a_stock_claim(self):
        reply = "Màu trắng size 38 còn hàng, số lượng 5 đôi ạ."

        self.assertEqual(
            grounded_output(reply, state(inventory("SKU-SN-CAS-38-TRANG", qty=5))),
            reply)

    def test_an_inventory_check_grounds_an_out_of_stock_claim(self):
        reply = "Màu đen size 38 hiện hết hàng ạ."

        self.assertEqual(
            grounded_output(reply, state(inventory("SKU-SN-CAS-38-DEN", qty=0))),
            reply)

    def test_an_exact_sku_search_that_misses_grounds_a_non_existence_claim(self):
        """Asking for one sku and getting nothing back is real evidence."""
        reply = "Mẫu này không có trong danh mục sản phẩm ạ."

        self.assertEqual(
            grounded_output(reply, state(search(sku="SKU-SN-CAS-38-HONG"))), reply)

    def test_unknown_sku_from_inventory_grounds_a_non_existence_claim(self):
        reply = "Sản phẩm này không có trong catalog ạ."

        self.assertEqual(
            grounded_output(reply,
                            state(inventory("SKU-NOPE", error="unknown_sku"))),
            reply)

    def test_a_free_text_hit_still_does_not_ground_a_stock_claim(self):
        """Finding the product says nothing about how many are left."""
        reply = "Màu trắng size 38 còn hàng ạ."

        grounded = grounded_output(
            reply, state(search(query="Urban Classic", items=[ITEM])))

        self.assertIn(REFUSAL, grounded)


class UnaffectedSpeechTests(unittest.TestCase):
    """The guard must not fire on sentences that make no availability claim."""

    def test_an_ordinary_question_is_untouched(self):
        reply = "Anh cho em xin size và màu anh muốn lấy nhé?"

        self.assertEqual(grounded_output(reply, state()), reply)

    def test_a_policy_answer_is_untouched(self):
        reply = "Đổi trả trong 7 ngày kể từ ngày nhận hàng ạ."

        self.assertEqual(grounded_output(reply, state()), reply)

    def test_recalling_a_remembered_choice_is_not_a_stock_claim(self):
        reply = "Anh đã chọn Giày sneaker Urban Classic màu xám size 38 đúng không ạ?"

        self.assertEqual(grounded_output(reply, state()), reply)


if __name__ == "__main__":
    unittest.main()
