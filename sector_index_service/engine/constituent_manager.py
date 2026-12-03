from collections import defaultdict


def active_constituents(constituents, group_code, day):
    active = [
        item.ins_code for item in constituents
        if item.group_code == group_code and item.active_on(day)
    ]
    if len(active) != len(set(active)):
        raise ValueError(f"overlapping membership intervals for {group_code} on {day}")
    return tuple(sorted(active))


def validate_membership_intervals(constituents):
    grouped = defaultdict(list)
    for item in constituents:
        grouped[(item.group_code, item.ins_code)].append(item)
    for (group_code, ins_code), intervals in grouped.items():
        ordered = sorted(intervals, key=lambda item: item.valid_from)
        for previous, current in zip(ordered, ordered[1:]):
            if previous.valid_to is None or previous.valid_to > current.valid_from:
                raise ValueError(f"overlapping membership intervals for {group_code}/{ins_code}")


def rebalance_due(previous_date, current_date, frequency="monthly"):
    if frequency not in {"monthly", "quarterly"}:
        raise ValueError("frequency must be monthly or quarterly")
    if previous_date is None:
        return True
    if frequency == "monthly":
        return previous_date[:7] != current_date[:7]
    previous_quarter = (int(previous_date[5:7]) - 1) // 3
    current_quarter = (int(current_date[5:7]) - 1) // 3
    return previous_date[:4] != current_date[:4] or previous_quarter != current_quarter


def monthly_rebalance_due(previous_date, current_date):
    return rebalance_due(previous_date, current_date, "monthly")
