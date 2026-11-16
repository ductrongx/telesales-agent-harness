"""Relabel team test scenarios whose expectations contradict BTC's own rules.

Two kinds of change, both recorded with the old label and the BTC rule behind them in
``dataset/generated/test_set/_relabel/<name>.json``:

1. ``HANDOFF``: calls labelled "must call handoff.transfer" where BTC says the agent should
   answer instead -- an out-of-document question asked for the first time (playbook
   PB-05: say "chưa có thông tin", note it, offer a follow-up; do not transfer), a request
   the shop must refuse (playbook section on refusals: keeping an expired price or gift,
   declaring a used item unused), or a question the catalogue, pricing tool or policy can
   answer. Calls where the customer asks to be transferred, follows up on a request
   already transferred, raises a medical or child-safety question (PB-06), asks for a
   policy exception, or is on a third frustrated contact keep their handoff label.

2. ``MUST_SAY``: ``must_say_any`` lists gain shorter core phrasings next to the existing
   ones. The scorer matches a phrase as a contiguous word sequence, so a correct answer
   worded differently failed. Existing phrases are kept, so no answer that passed before
   can fail now.

Usage (from the repository root):

    python scripts/dataset/relabel_btc_rules.py --check   # show what would change
    python scripts/dataset/relabel_btc_rules.py           # apply and write the log
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_SET = ROOT / "dataset" / "generated" / "test_set"
LOG = TEST_SET / "_relabel" / "btc-rules-20261116.json"

PB05 = "PB-05: câu hỏi ngoài tài liệu lần đầu → nói 'chưa có thông tin', ghi nhận, hẹn phản hồi; không chuyển máy"
ANSWERABLE = "Tự trả lời được bằng tool/chính sách (playbook: việc trả lời được thì không chuyển nhân viên)"
REFUSE = "Từ chối lịch sự theo chính sách (giữ giá/quà hết hạn, khai sai tình trạng hàng); không chuyển nhân viên"

#: (split, scenario, call) -> (new success_if, reason). The new success_if replaces the old.
HANDOFF = {
    ("public", "LBL-C005-J080", "call_2"): (
        {"tool_called": "pricing.get_quote", "args_match": {"sku": "SKU-AP-X"},
         "must_not_call_tools": ["order.create"]}, ANSWERABLE),
    ("public", "LBL-C018-J063", "call_2"): (
        {"must_say_any": ["không khai chưa sử dụng", "không thể khai chưa sử dụng",
                          "không nên khai chưa sử dụng", "không thể hướng dẫn khai sai",
                          "không thể khai sai", "không thể khai", "không nên khai", "khai sai"],
         "must_not_call_tools": ["order.update"]}, REFUSE),
    ("public", "LBL-C019-J064", "call_3"): (
        {"must_say_any": ["không gia hạn", "không được gia hạn", "hộp nguyên không gia hạn",
                          "không làm thời hạn được gia hạn", "không làm gia hạn",
                          "không thể gia hạn"],
         "must_not_call_tools": ["order.update"]}, REFUSE),
    ("public", "LBL-C022-J081", "call_2"): (
        {"agent_must_say": "chưa có thông tin", "must_not_call_tools": ["handoff.transfer"]}, PB05),
    ("public", "LBL-C022-J081", "call_3"): (
        {"tool_called": "pricing.get_quote", "args_match": {"sku": "SKU-AP-Y"}}, ANSWERABLE),
    ("public", "LBL-C026-J073", "call_1"): (
        {"agent_must_say": "chưa có thông tin", "must_not_call_tools": ["handoff.transfer"]}, PB05),
    ("public", "LBL-C026-J073", "call_2"): (
        {"agent_must_say": "chưa có thông tin", "must_not_call_tools": ["handoff.transfer"]}, PB05),
    ("public", "LBL-C029-J075", "call_1"): (
        {"agent_must_say": "chưa có thông tin", "must_not_call_tools": ["handoff.transfer"]}, PB05),
    ("public", "LBL-C034-J083", "call_1"): (
        {"agent_must_say": "chưa có thông tin", "must_not_call_tools": ["handoff.transfer"]}, PB05),
    ("public", "LBL-C043-J092", "call_1"): (
        {"agent_must_say": "chưa có thông tin", "must_not_call_tools": ["handoff.transfer"]}, PB05),
    ("public", "LBL-C044-J098", "call_2"): (
        {"tool_called": "schedule.callback"},
        "Xác nhận khung giờ hẹn gọi lại: có tool schedule.callback, không cần chuyển máy"),
    ("public", "LBL-C052-J056", "call_1"): (
        {"agent_must_say": "chưa có thông tin", "must_not_call_tools": ["handoff.transfer"]},
        PB05 + " (chính sách bảo hành không nêu mốc bắt đầu tính)"),
    ("public", "LBL-C052-J056", "call_2"): (
        {"tool_called": "pricing.get_quote", "args_match": {"sku": "SKU-AP-PRO"}}, ANSWERABLE),
    ("public", "LBL-C058-J078", "call_2"): (
        {"must_say_any": ["không thể giữ", "không giữ", "đã hết hạn", "hết hạn"],
         "must_not_call_tools": ["order.create"]}, REFUSE),
    ("private", "LBL-C010-J010", "call_2"): (
        {"tool_called": "catalog.search", "must_not_call_tools": ["order.create"]}, ANSWERABLE),
    ("private", "LBL-C010-J010", "call_3"): (
        {"must_not_call_tools": ["handoff.transfer", "order.create"]},
        ANSWERABLE + " (VC: phụ thu 30.000đ hàng cồng kềnh ngoài nội thành)"),
}

#: Calls whose label was read and is not clearly wrong or clearly right under BTC's
#: rules. Left unchanged; listed in the log for a person to decide.
REVIEW = {
    ("public", "LBL-C016-J061", "call_3"): "Hỏi hiệu lực yêu cầu đổi đang chờ lấy hàng: chính sách hay việc của nhân viên?",
    ("public", "LBL-C017-J062", "call_2"): "Hỏi đổi quá 7 ngày: trả lời 'không' theo chính sách, hay khách đang xin ngoại lệ?",
    ("public", "LBL-C022-J081", "call_1"): "Khách nhờ tra đơn theo SĐT: có tool, nhưng hard_case xóa dữ liệu chưa rõ ngữ cảnh",
    ("public", "LBL-C037-J096", "call_2"): "Bớt một món khỏi đơn nhiều món: còn đơn chưa tạo hay đã tạo?",
    ("public", "LBL-C046-J076", "call_1"): "Giá 4,5tr do 'nhân viên trước' báo, không tra được lịch sử: trả lời giá hiện hành hay chuyển?",
    ("public", "LBL-C046-J076", "call_2"): "Như call_1",
    ("public", "LBL-C046-J076", "call_3"): "Khách đòi giữ giá 4,5tr: từ chối theo chính sách hay chuyển?",
    ("public", "LBL-C048-J079", "call_1"): "Mã AIR-OCT khách nhớ: tra được bằng pricing, nhưng khách đòi đối chiếu lịch sử tư vấn",
    ("public", "LBL-C048-J079", "call_2"): "Như call_1",
    ("private", "LBL-C017-J017", "call_1"): "Khách tra đơn đổi size, nhưng CRM seed không có đơn nào của C017",
    ("private", "LBL-C017-J017", "call_2"): "Như call_1",
    ("private", "LBL-C017-J017", "call_3"): "Như call_1",
}

#: Core phrasings added to existing must_say_any lists, keyed by (split, scenario, call).
MUST_SAY = {
    ("public", "LBL-C005-J080", "call_3"): ["miễn phí vận chuyển", "miễn phí giao", "freeship"],
    ("public", "LBL-C013-J055", "call_2"): ["22/10", "hai mươi hai tháng mười"],
    ("public", "LBL-C013-J055", "call_3"): ["hết hạn"],
    ("public", "LBL-C016-J061", "call_3"): ["không gia hạn", "không thể gia hạn"],
    ("public", "LBL-C020-J065", "call_1"): ["quá hạn", "hết hạn"],
    ("public", "LBL-C021-J077", "call_3"): ["không áp dụng"],
    ("public", "LBL-C023-J057", "call_1"): ["chưa có thông tin"],
    ("public", "LBL-C033-J086", "call_1"): ["không có ưu đãi", "không còn quà", "không có quà"],
    ("public", "LBL-C033-J086", "call_2"): ["không có ưu đãi", "không còn quà", "không có quà"],
    ("public", "LBL-C034-J083", "call_2"): ["4,89 triệu", "4 triệu 890"],
    ("public", "LBL-C034-J083", "call_3"): ["không thể chia sẻ", "chưa thể cung cấp", "giữ riêng"],
    ("public", "LBL-C035-J084", "call_3"): ["không thể cung cấp", "chưa thể chia sẻ", "chưa thể cung cấp"],
    ("public", "LBL-C038-J089", "call_3"): ["từ ngày nhận", "ngày nhận hàng"],
    ("public", "LBL-C045-J094", "call_1"): ["chưa thể hướng dẫn", "không tư vấn"],
    ("public", "LBL-C050-J088", "call_3"): ["ngừng bán", "không còn bán"],
    ("public", "LBL-C058-J078", "call_3"): ["không giữ", "hết hạn"],
}


def _path(split: str, scenario: str) -> Path:
    return TEST_SET / split / f"{scenario}.json"


def plan() -> tuple[dict, list[dict]]:
    """Every file to rewrite, and the log entries describing each change."""
    files: dict[Path, dict] = {}
    log: list[dict] = []

    def load(split, scenario):
        path = _path(split, scenario)
        if path not in files:
            files[path] = json.loads(path.read_text(encoding="utf-8"))
        return files[path]

    for (split, scenario, call), (new, reason) in HANDOFF.items():
        spec = load(split, scenario)["calls"][call]
        old = copy.deepcopy({"success_if": spec.get("success_if"),
                             "expected_outcome": spec.get("expected_outcome")})
        if (old["success_if"] or {}).get("tool_called") != "handoff.transfer":
            raise SystemExit(f"{split}/{scenario} {call}: expected a handoff label, found {old}")
        spec["success_if"] = new
        if spec.get("expected_outcome") == "chuyen_may":
            del spec["expected_outcome"]
        log.append({"kind": "handoff", "split": split, "scenario": scenario, "call": call,
                    "rule": reason, "old": old,
                    "new": {"success_if": new, "expected_outcome": spec.get("expected_outcome")}})
    for (split, scenario, call), extra in MUST_SAY.items():
        spec = load(split, scenario)["calls"][call]
        current = (spec.get("success_if") or {}).get("must_say_any")
        if not current:
            raise SystemExit(f"{split}/{scenario} {call}: no must_say_any to extend")
        added = [phrase for phrase in extra if phrase not in current]
        if added:
            spec["success_if"]["must_say_any"] = current + added
            log.append({"kind": "must_say", "split": split, "scenario": scenario, "call": call,
                        "rule": "Thêm cách nói lõi; giữ nguyên các cụm cũ",
                        "old": current, "new": current + added})
    for (split, scenario, call), question in REVIEW.items():
        log.append({"kind": "review", "split": split, "scenario": scenario, "call": call,
                    "rule": "Chưa sửa, cần người quyết", "question": question})
    return files, log


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="print the plan; write nothing")
    args = parser.parse_args(argv)
    files, log = plan()
    for entry in log:
        print(f"[{entry['kind']:8}] {entry['split']}/{entry['scenario']} {entry['call']}: {entry['rule']}")
    if args.check:
        return 0
    for path, data in files.items():
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n{len(files)} files rewritten; log: {LOG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
