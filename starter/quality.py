from lib.types import BatchAction, RuleResult, RuleSpec


def summarize_rule(rule: RuleSpec, eligible_count: int, bad_ids: list[str]) -> RuleResult:
    """Nhận đặc tả rule, số đơn vị đủ điều kiện và danh sách ID lỗi có thể lặp.
    Trả RuleResult có ID chuẩn hóa, tỷ lệ đạt, outcome, severity và action.
    Mẫu số 0 cho NO_DATA và tỷ lệ None. Báo lỗi nếu số ID lỗi phân biệt vượt mẫu số.
    Q01 có 2/3 đơn vị lỗi, tỷ lệ đạt là 1/3. Q06 có 1/20 đơn vị lỗi vẫn đạt 0,95.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch2 s9–s19 và Ch3 s20–s31.
    """

    # 1. Loại bỏ ID trùng và sắp xếp
    bad = sorted(set(bad_ids))

    # 2. Kiểm tra số lượng ID lỗi không vượt mẫu số
    if len(bad) > eligible_count:
        raise ValueError("Number of distinct bad IDs exceeds eligible count")

    # 3. Trường hợp không có dữ liệu
    if eligible_count == 0:
        pass_rate = None
        outcome = "NO_DATA"
        action = "WARN" if rule.severity == "WARN" else "HOLD"

    # 4. Trường hợp có dữ liệu
    else:
        pass_count = eligible_count - len(bad)
        pass_rate = pass_count / eligible_count

        # So sánh bằng phép nhân chéo để tránh sai số float
        if pass_count * 100 >= rule.threshold * eligible_count:
            outcome = "PASS"
            action = "PASS"
        else:
            outcome = "FAIL"
            action = rule.action

    # 5. Trả về RuleResult
    return RuleResult(
        rule_id=rule.rule_id,
        eligible_count=eligible_count,
        bad_ids=bad,
        pass_rate=pass_rate,
        outcome=outcome,
        severity=rule.severity,
        action=action,
    )


def decide_action(results: list[RuleResult]) -> BatchAction:
    """Nhận danh sách RuleResult của cùng lô.
    Trả BatchAction nghiêm trọng nhất theo thứ tự của rule.
    Danh sách rỗng trả PASS.
    Một kết quả WARN và một kết quả QUARANTINE cho action QUARANTINE.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch2 s9–s19 và Ch3 s20–s31.
    """

    # Thứ tự mức độ nghiêm trọng
    priority = {
        "PASS": 0,
        "WARN": 1,
        "QUARANTINE": 2,
        "HOLD": 3,
    }

    # Danh sách rỗng trả về PASS
    if not results:
        return "PASS"

    # Chọn action có mức độ nghiêm trọng cao nhất
    return max(
        (result.action for result in results),
        key=lambda action: priority[action]
    )