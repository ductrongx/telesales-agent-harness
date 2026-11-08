"""Pure presentation calculations: assumptions are not observed sales outcomes."""
import math


def estimate_impact(*, monthly_volume, baseline_minutes, autonomous_pct,
                    assisted_minutes, hourly_cost, monthly_ai_cost):
    values = (monthly_volume, baseline_minutes, autonomous_pct, assisted_minutes, hourly_cost, monthly_ai_cost)
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           or not math.isfinite(value) or value < 0 for value in values) or autonomous_pct > 100:
        raise ValueError("Invalid business assumptions")
    before = monthly_volume * baseline_minutes / 60
    after = monthly_volume * (1 - autonomous_pct / 100) * assisted_minutes / 60
    capacity = before - after
    return {"before_hours": before, "after_hours": after, "capacity_hours": capacity,
            "capacity_value": capacity * hourly_cost,
            "net_capacity_value": capacity * hourly_cost - monthly_ai_cost}


def report_rows(report):
    """Whitelist numeric BTC output; never render untrusted examples or raw report text."""
    if not isinstance(report, dict) or not isinstance(report.get("system"), dict):
        raise ValueError("Not a BTC report")
    count = report.get("n_scenarios")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("Missing scenario count")
    baseline = report.get("baseline", {})
    if not isinstance(baseline, dict):
        raise ValueError("Invalid baseline")

    def metric(section, key, sub=None, percent=True):
        value = section.get(key)
        if sub and isinstance(value, dict):
            value = value.get(sub)
        if isinstance(value, dict):
            value = value.get("value")
        if value is None:
            return None
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or value < 0 or (percent and value > 100)):
            raise ValueError("Invalid metric")
        return value

    rows = []
    for label, key, sub, percent in (
        ("Hỏi lại không cần thiết · RQR (%) ↓", "repeat_question_rate", None, True),
        ("Tiếp nối ngữ cảnh · CCR (%) ↑", "context_carryover_rate", None, True),
        ("Hoàn thành nhiệm vụ · TSR (%) ↑", "task_success_rate", None, True),
        ("Sai giá / ưu đãi · HR (%) ↓", "hallucination_rate", "price_promo_only", True),
        ("Lượt thoại trung bình / cuộc", "avg_turns_per_call", None, False),
    ):
        system = metric(report["system"], key, sub, percent)
        base = metric(baseline, key, sub, percent)
        rows.append({"Chỉ số": label, "Baseline": base, "Hệ thống": system,
                     "Chênh lệch": None if base is None or system is None else round(system - base, 2)})
    if not any(row["Hệ thống"] is not None for row in rows):
        raise ValueError("No supported metrics")
    return count, rows
