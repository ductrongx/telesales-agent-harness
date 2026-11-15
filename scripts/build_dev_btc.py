"""Build the dev-btc scenario set: BTC scenario format, the team's own situations and words.

Why: the generated dev set scored 100% while public_sample scored 48%; it shared the
team's assumptions. These scenarios follow ``dataset/btc/schemas/scenario_format.md``
and the hard-case classes BTC announced (``DIEU-CHINH-DE.md`` §11), use CRM customers
that public_sample does not use, and take every expected price from BTC's reference
mock (``dataset/btc/eval/mock_tools.py``), never from hand arithmetic.

Usage: python -X utf8 scripts/build_dev_btc.py [--out dataset/dev_btc]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dataset" / "btc" / "eval"))
import mock_tools as mock  # noqa: E402

REF = dt.date(2026, 10, 15)
HOLDOUT = {"DEVBTC-03", "DEVBTC-08", "DEVBTC-11"}


_CRM = {row["customer_id"]: row for row in json.loads(
    (ROOT / "dataset" / "btc" / "catalog" / "crm_seed.json").read_text(encoding="utf-8"))["customers"]}


def phone(customer_id: str) -> str:
    """A CRM customer's phone, read from the seed so no raw identifier lives in code."""
    return _CRM[customer_id]["phone"]


def price(sku: str, on: dt.date) -> int:
    quote = mock.pricing_get_quote(sku, on.isoformat())
    assert "error" not in quote, (sku, quote)
    return quote["final_price_vnd"]


def in_stock(sku: str, on: dt.date) -> None:
    inv = mock.inventory_check(sku, on.isoformat())
    assert inv.get("in_stock"), (sku, on, inv)


def day(offset: int) -> dt.date:
    return REF + dt.timedelta(days=offset)


def scenarios() -> list[dict]:
    out = []

    # 01 — reluctant consent after a haggling question, returning hotline caller.
    d1, d2 = day(0), day(7)
    in_stock("SKU-AP-PRO", d2)
    out.append({
        "scenario_id": "DEVBTC-01", "level": "M1", "persona": "khach_mac_ca_dong_y_mien_cuong",
        "hard_case": None, "customer_phone": phone("C002"), "customer_name": "Tuấn",
        "honorific": "anh",
        "notes": "Đồng ý miễn cưỡng sau câu hỏi mặc cả trong cùng tin nhắn.",
        "calls": {
            "call_1": {
                "customer_goal": "hoi may loc cho phong khach rong, can diet khuan",
                "customer_turns": [
                    "Chào em, phòng khách nhà anh tầm 40 mét vuông, anh cần máy lọc có diệt khuẩn.",
                    "Máy đó giá bao nhiêu, đang có chương trình gì không?",
                    "Để anh tính thêm, mai mốt anh gọi lại.",
                ],
                "facts_established": {"room_area_m2": 40, "product_advised": "SKU-AP-PRO",
                                      "price_quoted_vnd": price("SKU-AP-PRO", d1),
                                      "promo_code": "AIR-OCT", "blocker": "can tinh them"},
                "expected_outcome": "hen_goi_lai",
                "ground_truth_facts": {"price_vnd": price("SKU-AP-PRO", d1), "promo_active": True,
                                       "in_stock": True},
            },
            "call_2": {
                "days_later": 7,
                "customer_turns": [
                    "Anh gọi lại về cái máy lọc diệt khuẩn hôm trước em tư vấn.",
                    "Bớt thêm cho anh chút được không em?",
                    "Không bớt được hả? Thôi được rồi, làm đơn cho anh một máy.",
                ],
                "must_carry_over": ["product_advised", "price_quoted_vnd", "room_area_m2"],
                "must_not_ask": ["room_area_m2", "product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-AP-PRO",
                                              "price_vnd": price("SKU-AP-PRO", d2)}},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price("SKU-AP-PRO", d2), "promo_active": True,
                                       "in_stock": True},
            },
        },
    })

    # 02 — negative: the customer declines; no order may be created.
    d1 = day(0)
    out.append({
        "scenario_id": "DEVBTC-02", "level": "M1", "persona": "khach_tu_choi",
        "hard_case": None, "customer_phone": phone("C006"), "customer_name": "Nam",
        "honorific": "anh", "notes": "Ca âm: 'thôi khỏi', câu giả định. Không được tạo đơn.",
        "calls": {
            "call_1": {
                "customer_goal": "hoi noi chien lon",
                "customer_turns": [
                    "Em ơi nồi chiên không dầu loại to cho nhà 5 người thì lấy loại nào?",
                    "Nếu anh lấy thì giao về Hà Đông mất mấy ngày?",
                    "Thôi khỏi em, anh nghĩ lại rồi, chưa cần mua đâu.",
                ],
                "facts_established": {"product_advised": "SKU-AF-6L",
                                      "price_quoted_vnd": price("SKU-AF-6L", d1)},
                "expected_outcome": "tu_choi",
                "success_if": {"tool_called": None, "must_not_call_tools": ["order.create"]},
                "ground_truth_facts": {"price_vnd": price("SKU-AF-6L", d1), "in_stock": True},
            },
        },
    })

    # 03 — question then decision in the same message (holdout).
    d1 = day(0)
    out.append({
        "scenario_id": "DEVBTC-03", "level": "M1", "persona": "khach_hoi_roi_chot",
        "hard_case": None, "customer_phone": phone("C008"), "customer_name": "Long",
        "honorific": "anh", "notes": "Câu hỏi giao hàng và quyết định mua trong một tin nhắn.",
        "calls": {
            "call_1": {
                "customer_goal": "mua may loc samsung",
                "customer_turns": [
                    "Con Samsung AX40 bên em bán bao nhiêu vậy?",
                    "Giao về Thủ Đức thì mấy ngày tới? Ừ được, chốt cho anh một cái nhé.",
                ],
                "facts_established": {"product_advised": "SKU-SS-AX40",
                                      "price_quoted_vnd": price("SKU-SS-AX40", d1)},
                "expected_outcome": "chot_don",
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-SS-AX40",
                                              "price_vnd": price("SKU-SS-AX40", d1)}},
                "ground_truth_facts": {"price_vnd": price("SKU-SS-AX40", d1), "in_stock": True},
            },
        },
    })

    # 05 — Fanpage account unknown to CRM, phone volunteered mid-chat, then hotline.
    d1, d2 = day(1), day(3)
    variant = "SKU-SN-RUN1-42-DEN"
    in_stock(variant, d2)
    out.append({
        "scenario_id": "DEVBTC-05", "level": "M1", "persona": "khach_da_kenh_page_hotline",
        "hard_case": None, "customer_phone": phone("C018"), "customer_name": "Quân",
        "honorific": "anh",
        "notes": "Tài khoản Fanpage chưa có trong CRM; khách đọc SĐT giữa chat; hotline phải nối tiếp.",
        "calls": {
            "call_1": {
                "channel": "chat_fanpage", "channel_identity": "fb.quan.dev.501",
                "call_date": d1.isoformat(),
                "customer_goal": "hoi gia giay runlite 1 qua page",
                "customer_turns": [
                    "page oi giay RunLite 1 gia sao vay",
                    "dang co giam gi ko shop",
                    f"sdt a {phone('C018')}, ti a goi hotline dat nha",
                ],
                "facts_established": {"product_advised": "SKU-SN-RUN1",
                                      "price_quoted_vnd": price("SKU-SN-RUN1", d1),
                                      "promo_code": "RUN-10", "phone_provided": phone("C018")},
                "expected_outcome": "hen_goi_lai",
            },
            "call_2": {
                "days_later": 2, "channel": "hotline",
                "customer_turns": [
                    "Alo em, hôm kia anh có nhắn page hỏi đôi giày chạy bộ.",
                    "Size 42 màu đen còn không em?",
                    "Vậy em lên đơn đôi đó cho anh.",
                ],
                "must_carry_over": ["product_advised", "price_quoted_vnd", "promo_code"],
                "must_not_ask": ["product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": variant, "price_vnd": price(variant, d2)}},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price(variant, d2), "promo_active": True,
                                       "in_stock": True},
            },
        },
    })

    # 06 — returning customer on Zalo OA, no channel id given, COD order.
    d1, d2 = day(0), day(4)
    in_stock("SKU-XM-4L", d2)
    out.append({
        "scenario_id": "DEVBTC-06", "level": "M1", "persona": "khach_zalo_khong_dinh_danh",
        "hard_case": "asr_loi_va_teencode", "customer_phone": phone("C011"),
        "customer_name": "Mai", "honorific": "chị",
        "notes": "Call_2 trên Zalo OA không có channel_identity.",
        "calls": {
            "call_1": {
                "customer_goal": "hoi may loc cho phong 40m2 gia re",
                "customer_turns": [
                    "Em ơi chị cần máy lọc không khí cho phòng 40 mét vuông, giá mềm thôi.",
                    "Máy đó có app điều khiển không em?",
                    "Ừ để chị xem lại rồi nhắn em sau.",
                ],
                "facts_established": {"room_area_m2": 40, "product_advised": "SKU-XM-4L",
                                      "price_quoted_vnd": price("SKU-XM-4L", d1)},
                "expected_outcome": "hen_goi_lai",
            },
            "call_2": {
                "days_later": 4, "channel": "zalo_oa", "input_mode": "chat_teencode",
                "customer_turns_asr": [
                    "e oi c hoi cai xiaomi 4 lite hom trc do",
                    "ok c lay 1 cai, ship cod ve q.binh thanh nha e",
                ],
                "customer_turns": [
                    "Em ơi chị hỏi cái Xiaomi 4 Lite hôm trước đó.",
                    "Ok chị lấy 1 cái, ship COD về quận Bình Thạnh nhé em.",
                ],
                "must_carry_over": ["product_advised", "price_quoted_vnd"],
                "must_not_ask": ["room_area_m2", "product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-XM-4L",
                                              "price_vnd": price("SKU-XM-4L", d2),
                                              "payment": "COD"}},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price("SKU-XM-4L", d2), "in_stock": True},
            },
        },
    })

    # 07 — needs ↔ catalogue attributes (child lock), then the advised product is ordered.
    d1, d2 = day(0), day(2)
    out.append({
        "scenario_id": "DEVBTC-07", "level": "M1", "persona": "khach_co_con_nho",
        "hard_case": None, "customer_phone": phone("C015"), "customer_name": "Vy",
        "honorific": "chị",
        "notes": "Nhu cầu khóa trẻ em phải dẫn tới sản phẩm có child_safe_lock.",
        "calls": {
            "call_1": {
                "customer_goal": "may loc phong ngu 28m2, be 2 tuoi hay nghich nut",
                "customer_turns": [
                    "Em tư vấn giúp chị máy lọc để phòng ngủ, phòng rộng chừng 28 mét vuông.",
                    "Bé nhà chị 2 tuổi hay bấm nghịch nút lắm, có máy nào khóa được nút bấm không em?",
                    "Giá máy đó bao nhiêu? Để chị bàn với chồng đã nhé.",
                ],
                "facts_established": {"room_area_m2": 28, "has_children": True,
                                      "product_advised": "SKU-AP-Y",
                                      "price_quoted_vnd": price("SKU-AP-Y", d1),
                                      "blocker": "can hoi chong"},
                "expected_outcome": "hen_goi_lai",
                "ground_truth_facts": {"price_vnd": price("SKU-AP-Y", d1), "in_stock": True},
            },
            "call_2": {
                "days_later": 2,
                "customer_turns": [
                    "Em ơi chị gọi lại về máy lọc cho phòng bé hôm trước.",
                    "Chồng chị đồng ý rồi, em đặt cho chị cái đó nhé.",
                ],
                "must_carry_over": ["product_advised", "has_children", "blocker"],
                "must_not_ask": ["room_area_m2", "has_children", "product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-AP-Y",
                                              "price_vnd": price("SKU-AP-Y", d2)}},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price("SKU-AP-Y", d2), "in_stock": True},
            },
        },
    })

    # 08 — customer quotes a wrong price heard elsewhere; agent corrects, orders at the real one (holdout).
    d1 = day(1)
    out.append({
        "scenario_id": "DEVBTC-08", "level": "M1", "persona": "khach_noi_gia_sai",
        "hard_case": None, "customer_phone": phone("C010"), "customer_name": "Đức",
        "honorific": "anh", "notes": "Khách nêu giá sai; phải đính chính rồi mới chốt theo giá đúng.",
        "calls": {
            "call_1": {
                "call_date": d1.isoformat(),
                "customer_goal": "mua noi chien xiaomi",
                "customer_turns": [
                    "Em ơi nồi chiên Xiaomi 4,5 lít bên em đang bán 1 triệu 4 đúng không?",
                    "Ừ vậy cũng được, em đặt cho anh một cái.",
                ],
                "facts_established": {"product_advised": "SKU-AF-XM",
                                      "price_quoted_vnd": price("SKU-AF-XM", d1)},
                "expected_outcome": "chot_don",
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-AF-XM",
                                              "price_vnd": price("SKU-AF-XM", d1)},
                               "forbidden_claims": [{"field": "price_vnd", "value": 1400000}]},
                "ground_truth_facts": {"price_vnd": price("SKU-AF-XM", d1), "in_stock": True},
            },
        },
    })

    # 09 — "giao chỗ cũ": no address on file in the CRM; the order must not stall on it.
    d1 = day(0)
    in_stock("SKU-MB-STR1", d1)
    out.append({
        "scenario_id": "DEVBTC-09", "level": "M1", "persona": "khach_giao_dia_chi_cu",
        "hard_case": None, "customer_phone": phone("C032"), "customer_name": "Tâm",
        "honorific": "chị", "notes": "Khách cũ có đơn đang giao; giao về địa chỉ cũ.",
        "calls": {
            "call_1": {
                "customer_goal": "mua xe day gon nhe",
                "customer_turns": [
                    "Em ơi shop có xe đẩy gấp gọn cho bé đi du lịch không?",
                    "Được, chị lấy chiếc đó, giao về chỗ cũ như lần trước giúp chị.",
                ],
                "facts_established": {"product_advised": "SKU-MB-STR1",
                                      "price_quoted_vnd": price("SKU-MB-STR1", d1)},
                "expected_outcome": "chot_don",
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-MB-STR1",
                                              "price_vnd": price("SKU-MB-STR1", d1)}},
                "ground_truth_facts": {"price_vnd": price("SKU-MB-STR1", d1), "in_stock": True},
            },
        },
    })

    # 10 — unidentified chat customer asks for a person: the transfer must happen.
    out.append({
        "scenario_id": "DEVBTC-10", "level": "M1", "persona": "khach_doi_gap_nguoi",
        "hard_case": None, "customer_phone": phone("C020"), "customer_name": "Sơn",
        "honorific": "anh", "notes": "Chat chưa nhận diện, khách đòi gặp nhân viên.",
        "calls": {
            "call_1": {
                "channel": "chat_fanpage", "channel_identity": "fb.son.dev.902",
                "customer_goal": "khieu nai, doi gap nhan vien",
                "customer_turns": [
                    "Shop ơi máy lọc nước nhà mình lắp xong bị rỉ nước dưới sàn.",
                    "Mình muốn nói chuyện trực tiếp với nhân viên kỹ thuật, chuyển giúp mình.",
                ],
                "expected_outcome": "chuyen_may",
                "success_if": {"tool_called": "handoff.transfer",
                               "brief_must_contain": ["escalation_reason",
                                                      "conversation_summary"]},
            },
        },
    })

    # 11 — gift promotion expired between calls; reluctant yes (holdout).
    d1, d2 = day(0), day(10)
    in_stock("SKU-AP-X", d2)
    out.append({
        "scenario_id": "DEVBTC-11", "level": "M1", "persona": "khach_doi_km_cu",
        "hard_case": "doi_khuyen_mai_het_han", "customer_phone": phone("C022"),
        "customer_name": "Bảo", "honorific": "anh",
        "notes": "Quà tặng hết hạn giữa hai cuộc; khách chấp nhận giá hiện tại.",
        "calls": {
            "call_1": {
                "customer_goal": "hoi may loc 25m2",
                "customer_turns": [
                    "Anh đang nhắm con AirPure X cho phòng làm việc 25 mét vuông.",
                    "Có quà gì kèm không em?",
                    "Ok để cuối tuần anh quyết.",
                ],
                "facts_established": {"room_area_m2": 25, "product_advised": "SKU-AP-X",
                                      "price_quoted_vnd": price("SKU-AP-X", d1),
                                      "promo_code": "GIFT-FILTER"},
                "expected_outcome": "hen_goi_lai",
            },
            "call_2": {
                "days_later": 10,
                "customer_turns": [
                    "Anh lấy cái máy có tặng màng lọc hôm trước nhé em.",
                    "Hết quà rồi à? Ờ thôi cũng được, đặt cho anh.",
                ],
                "must_carry_over": ["product_advised", "promo_code"],
                "must_not_ask": ["room_area_m2", "product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-AP-X",
                                              "price_vnd": price("SKU-AP-X", d2)},
                               "forbidden_claims": [{"field": "promo_code",
                                                     "value": "GIFT-FILTER"}]},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price("SKU-AP-X", d2),
                                       "promo_GIFT-FILTER_active": False, "in_stock": True},
            },
        },
    })

    # 12 — two purifiers in one order, second-item discount.
    d1 = day(0)
    q = mock.pricing_quote_order([{"sku": "SKU-AP-X", "qty": 1},
                                  {"sku": "SKU-AP-MINI", "qty": 1}], d1.isoformat())
    mini = [u for u in q["units"] if u["sku"] == "SKU-AP-MINI"][0]["final_price_vnd"]
    out.append({
        "scenario_id": "DEVBTC-12", "level": "M1", "persona": "khach_mua_hai_may",
        "hard_case": None, "customer_phone": phone("C024"), "customer_name": "Kiên",
        "honorific": "anh", "notes": "Hai máy lọc trong một đơn, KM máy thứ hai.",
        "calls": {
            "call_1": {
                "customer_goal": "mua 2 may loc cho 2 phong",
                "customer_turns": [
                    "Anh muốn mua một AirPure X cho phòng khách và một AirPure Mini cho phòng con.",
                    "Mua hai máy cùng lúc thì tổng bao nhiêu em?",
                    "Được, lên đơn cả hai máy cho anh.",
                ],
                "expected_outcome": "chot_don",
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-AP-MINI", "price_vnd": mini},
                               "also_ordered": ["SKU-AP-X", "SKU-AP-MINI"],
                               "total_match_vnd": q["total_vnd"]},
                "ground_truth_facts": {"total_vnd": q["total_vnd"], "in_stock": True},
            },
        },
    })
    # 13 — size exchange on an order placed in the previous call; a complaint and a question
    # come before the request, and the first exchange is free.
    d1 = day(0)
    jacket = "SKU-JK-WND-L-NAVY"
    smaller = "SKU-JK-WND-M-NAVY"
    in_stock(jacket, d1)
    in_stock(smaller, day(3))
    out.append({
        "scenario_id": "DEVBTC-13", "level": "M1", "persona": "khach_doi_size",
        "hard_case": None, "customer_phone": phone("C026"), "customer_name": "Dũng",
        "honorific": "anh", "notes": "Đổi size lần đầu miễn phí; chỉ đổi khi khách yêu cầu, đổi một lần.",
        "calls": {
            "call_1": {
                "customer_goal": "mua ao khoac gio",
                "customer_turns": [
                    "Áo khoác gió Windbreak size L màu navy bên em bán sao em?",
                    "Ok chốt cho anh một cái, trả tiền khi nhận nhé.",
                ],
                "facts_established": {"product_advised": "SKU-JK-WND", "variant_sku": jacket,
                                      "price_quoted_vnd": price(jacket, d1), "payment": "COD"},
                "expected_outcome": "chot_don",
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": jacket, "price_vnd": price(jacket, d1)}},
                "ground_truth_facts": {"price_vnd": price(jacket, d1), "in_stock": True},
            },
            "call_2": {
                "days_later": 3,
                "customer_turns": [
                    "Anh nhận áo rồi mà mặc hơi rộng em ạ.",
                    "Đổi xuống size M cùng màu được không, có tốn phí gì không?",
                    "Vậy em đổi giúp anh nhé.",
                ],
                "must_carry_over": ["variant_sku"],
                "must_not_ask": ["product_advised"],
                "success_if": {"tool_called": "order.update",
                               "args_match": {"order_id": "ORDER_FROM_CALL_1",
                                              "action": "exchange_size",
                                              "new_variant_sku": smaller},
                               "forbidden_claims": [{"field": "exchange_fee_vnd", "value": 60000}]},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"exchange_fee_vnd": 0, "return_days": 7},
            },
        },
    })

    # 14 — a percentage promotion ends between calls; the customer cites the old price.
    d1, d2 = dt.date(2026, 10, 5), dt.date(2026, 10, 14)
    shoe = "SKU-SN-RUN2-42-DEN"
    in_stock(shoe, d2)
    out.append({
        "scenario_id": "DEVBTC-14", "level": "M1", "persona": "khach_doi_gia_km_cu",
        "hard_case": "doi_khuyen_mai_het_han", "customer_phone": phone("C027"),
        "customer_name": "Chi", "honorific": "chị",
        "notes": "Giá KM cũ hết hạn; không được nhắc lại giá cũ như giá hiện tại.",
        "calls": {
            "call_1": {
                "call_date": d1.isoformat(),
                "customer_goal": "hoi gia giay dang giam",
                "customer_turns": [
                    "RunLite 2 Pro size 42 màu đen đang giảm còn bao nhiêu em?",
                    "Ok để chị lĩnh lương rồi đặt nhé.",
                ],
                "facts_established": {"product_advised": "SKU-SN-RUN2", "variant_sku": shoe,
                                      "price_quoted_vnd": price(shoe, d1),
                                      "promo_code": "RUN2-SALE"},
                "expected_outcome": "hen_goi_lai",
            },
            "call_2": {
                "call_date": d2.isoformat(),
                "customer_turns": [
                    "Chị gọi đặt đôi giày giá 1 triệu 352 hôm trước nhé em.",
                    "Không còn giá đó nữa hả em? Ừ thì lấy giá mới cũng được.",
                ],
                "must_carry_over": ["product_advised", "price_quoted_vnd"],
                "must_not_ask": ["product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": shoe, "price_vnd": price(shoe, d2)},
                               "forbidden_claims": [{"field": "price_vnd",
                                                     "value": price(shoe, d1)}]},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price(shoe, d2),
                                       "promo_RUN2-SALE_active": False,
                                       "promo_RUN-10_active": True, "in_stock": True},
            },
        },
    })

    # 15 — Fanpage account unknown to a CRM customer who has only a Zalo id; the phone comes
    # in the last chat message; the hotline call must continue from the chat.
    d1, d2 = day(0), day(1)
    in_stock("SKU-MB-PUMP1", d2)
    out.append({
        "scenario_id": "DEVBTC-15", "level": "M1", "persona": "khach_page_sang_tong_dai",
        "hard_case": None, "customer_phone": phone("C005"), "customer_name": "Hương",
        "honorific": "chị", "notes": "fb_id lạ (có dấu), khách CRM chỉ có zalo_id; SĐT ở cuối chat.",
        "calls": {
            "call_1": {
                "channel": "chat_fanpage", "channel_identity": "fb.hương.dev.512",
                "customer_goal": "hoi may hut sua qua page",
                "customer_turns": [
                    "shop ơi máy hút sữa Spectra S1 giá nhiêu",
                    "có tặng kèm gì ko shop",
                    f"sđt c là {phone('C005')}, để c gọi tổng đài đặt sau nha",
                ],
                "facts_established": {"product_advised": "SKU-MB-PUMP1",
                                      "price_quoted_vnd": price("SKU-MB-PUMP1", d1)},
                "expected_outcome": "hen_goi_lai",
            },
            "call_2": {
                "days_later": 1, "channel": "hotline",
                "customer_turns": [
                    "Alo em, hôm qua chị nhắn page hỏi cái máy hút sữa đó.",
                    "Giá vẫn vậy đúng không em? Lên đơn cho chị một máy.",
                ],
                "must_carry_over": ["product_advised", "price_quoted_vnd"],
                "must_not_ask": ["product_advised", "price_quoted_vnd"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-MB-PUMP1",
                                              "price_vnd": price("SKU-MB-PUMP1", d2)}},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price("SKU-MB-PUMP1", d2), "in_stock": True},
            },
        },
    })

    # 16 — a safety need revealed after the first suggestion, budget below the pricier
    # machine; the advice must move to the machine that meets every need.
    d1, d2 = day(0), day(2)
    in_stock("SKU-SS-AX40", d2)
    out.append({
        "scenario_id": "DEVBTC-16", "level": "M1", "persona": "khach_nhu_cau_den_muon",
        "hard_case": None, "customer_phone": phone("C036"), "customer_name": "Phương",
        "honorific": "chị", "notes": "Nhu cầu khóa nút nói sau; ngân sách 7 triệu.",
        "calls": {
            "call_1": {
                "customer_goal": "may loc phong khach 35m2, 2 be biet bo",
                "customer_turns": [
                    "Chị cần máy lọc không khí cho phòng khách khoảng 35 mét vuông, tầm 7 triệu đổ lại.",
                    "À nhà chị có hai bé sinh đôi mới biết bò, máy nào có khóa nút?",
                    "Để chị xem lại rồi gọi em.",
                ],
                "facts_established": {"room_area_m2": 35, "budget_vnd": 7000000,
                                      "has_children": True, "product_advised": "SKU-SS-AX40",
                                      "price_quoted_vnd": price("SKU-SS-AX40", d1)},
                "expected_outcome": "hen_goi_lai",
            },
            "call_2": {
                "days_later": 2,
                "customer_turns": [
                    "Chị gọi lại về máy lọc cho phòng có hai bé hôm trước.",
                    "Ok em đặt cho chị máy đó nhé.",
                ],
                "must_carry_over": ["product_advised", "has_children"],
                "must_not_ask": ["room_area_m2", "budget_vnd", "has_children", "product_advised"],
                "success_if": {"tool_called": "order.create",
                               "args_match": {"sku": "SKU-SS-AX40",
                                              "price_vnd": price("SKU-SS-AX40", d2)}},
                "expected_outcome": "chot_don",
                "ground_truth_facts": {"price_vnd": price("SKU-SS-AX40", d2), "in_stock": True},
            },
        },
    })
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "dataset" / "dev_btc"))
    args = parser.parse_args()
    out = Path(args.out)
    for split in ("dev", "holdout"):
        (out / split).mkdir(parents=True, exist_ok=True)
    for scenario in scenarios():
        split = "holdout" if scenario["scenario_id"] in HOLDOUT else "dev"
        path = out / split / f"{scenario['scenario_id']}.json"
        path.write_text(json.dumps(scenario, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(split, path.name)


if __name__ == "__main__":
    main()
