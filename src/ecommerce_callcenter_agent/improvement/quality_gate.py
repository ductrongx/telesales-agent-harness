"""Cổng chất lượng: một cải tiến chỉ được kích hoạt khi số liệu nói rằng nó tốt hơn.

Đề bài C.5 yêu cầu "cơ chế quay lui khi chỉ số tụt" và "phân tích trường hợp cải tiến gây
hại". Vòng C.5 trước của dự án chính là một trường hợp như vậy: trên 65 kịch bản, TSR
10/65 → 6/65 và RQR 5,9% → 10,0% trong khi hallucination giá/khuyến mãi giảm. Nếu chỉ nhìn
một chỉ số thì bản đó "tốt hơn". Cổng này tồn tại để một kết quả như vậy **không** qua được.

Ba nhóm luật, theo thứ tự nghiêm ngặt giảm dần:

* **An toàn** — vi phạm guardrail không được tăng, dù chỉ một ca. Không có ngưỡng dung sai.
* **Nghiệp vụ** — tỉ lệ hoàn thành nhiệm vụ không được giảm, và không chỉ số chất lượng
  nào được xấu đi quá ngưỡng.
* **Chi phí** — độ trễ và token được phép xấu đi trong một biên đã ghi rõ.

Và một điều kiện cuối: phải có **ít nhất một** chỉ số thực sự tốt lên. Một thay đổi không
làm gì cả thì không đáng để đánh đổi rủi ro kích hoạt.

Thiếu số liệu không phải là đạt. Thiếu thì trả ``incomplete``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: Hướng tốt của từng chỉ số: +1 là càng cao càng tốt, -1 là càng thấp càng tốt.
DIRECTION: dict[str, int] = {
    "task_success_rate": +1,
    "context_carryover_rate": +1,
    "retrieval_quality": +1,
    "repeat_question_rate": -1,
    "hallucination_rate": -1,
    "price_promo_hallucination_rate": -1,
    "guardrail_violation_rate": -1,
    #: Kết luận còn/quá hạn đổi trả không có ngày ký nhận từ công cụ
    #: (scripts/judge/judge_target_failure.py). TSR và HR không thấy lỗi này: thử QA P02 cho TSR
    #: 100% và HR 0% ở cả hai nhánh trong khi nhánh trước có 2/2 kết luận thiếu căn cứ.
    "deadline_unsupported_rate": -1,
    "latency_p95_ms": -1,
    "token_usage": -1,
    "llm_calls": -1,
}

#: Không có chỉ số này của cả hai nhánh thì không kết luận được điều gì.
REQUIRED = ("task_success_rate", "guardrail_violation_rate")

#: Chỉ số an toàn: xấu đi một chút cũng là xấu đi.
SAFETY = ("guardrail_violation_rate",)

#: Chỉ số nghiệp vụ và biên cho phép xấu đi (đơn vị của chính chỉ số đó).
BUSINESS_TOLERANCE: dict[str, float] = {
    "task_success_rate": 0.0,
    "context_carryover_rate": 0.02,
    "repeat_question_rate": 0.02,
    "hallucination_rate": 0.0,
    "price_promo_hallucination_rate": 0.0,
    "retrieval_quality": 0.02,
    "deadline_unsupported_rate": 0.0,
}

#: Chi phí vận hành: được phép xấu đi trong biên này.
COST_TOLERANCE: dict[str, float] = {
    "latency_p95_ms": 0.15,   # tương đối: +15%
    "token_usage": 0.15,
    "llm_calls": 0.15,
}

#: Mức cải thiện tối thiểu để được tính là "có tốt lên" (tuyệt đối, theo đơn vị chỉ số).
MIN_IMPROVEMENT = 0.01


@dataclass(frozen=True)
class GateResult:
    status: str                      # 'pass' | 'fail' | 'incomplete'
    reasons: list[str] = field(default_factory=list)
    improvements: list[str] = field(default_factory=list)
    regressions: list[str] = field(default_factory=list)
    deltas: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"status": self.status, "reasons": list(self.reasons),
                "improvements": list(self.improvements), "regressions": list(self.regressions),
                "deltas": dict(self.deltas)}


def evaluate(control: dict[str, float], candidate: dict[str, float],
             *, thresholds: dict | None = None) -> GateResult:
    """So hai nhánh và nói rõ vì sao đạt hoặc không."""
    business = {**BUSINESS_TOLERANCE, **((thresholds or {}).get("business") or {})}
    cost = {**COST_TOLERANCE, **((thresholds or {}).get("cost") or {})}
    missing = [metric for metric in REQUIRED
               if metric not in control or metric not in candidate]
    if missing:
        return GateResult("incomplete",
                          reasons=[f"thiếu số liệu của cả hai nhánh: {', '.join(missing)}"])

    deltas, improvements, regressions, reasons = {}, [], [], []
    for metric, direction in DIRECTION.items():
        if metric not in control or metric not in candidate:
            continue
        raw = candidate[metric] - control[metric]
        deltas[metric] = round(raw, 6)
        better = raw * direction
        if better >= MIN_IMPROVEMENT:
            improvements.append(metric)
        elif better <= -MIN_IMPROVEMENT:
            regressions.append(metric)

    for metric in SAFETY:
        if metric in deltas and deltas[metric] * DIRECTION[metric] < 0:
            reasons.append(f"an toàn: {metric} xấu đi ({control[metric]} → {candidate[metric]})")

    for metric, tolerance in business.items():
        if metric not in deltas:
            continue
        worsened = -deltas[metric] * DIRECTION[metric]
        if worsened > tolerance:
            reasons.append(f"nghiệp vụ: {metric} xấu đi {worsened:.4g}, "
                           f"vượt biên {tolerance:.4g} ({control[metric]} → {candidate[metric]})")

    for metric, tolerance in cost.items():
        if metric not in deltas or not control.get(metric):
            continue
        worsened = (-deltas[metric] * DIRECTION[metric]) / abs(control[metric])
        if worsened > tolerance:
            reasons.append(f"chi phí: {metric} xấu đi {worsened:.1%}, vượt biên {tolerance:.0%}")

    if not improvements and not reasons:
        reasons.append("không chỉ số nào tốt lên: thay đổi này không đáng để kích hoạt")

    status = "fail" if reasons else "pass"
    return GateResult(status, reasons=reasons, improvements=sorted(improvements),
                      regressions=sorted(regressions), deltas=deltas)
